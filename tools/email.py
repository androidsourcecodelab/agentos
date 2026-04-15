import base64
import logging
import re
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError


LOGGER = logging.getLogger(__name__)
SCOPES = ["https://www.googleapis.com/auth/gmail.send"]
EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


class EmailToolError(Exception):
    pass


def is_valid_email(address: str) -> bool:
    return bool(EMAIL_REGEX.fullmatch(address.strip()))


def build_confirmation_message(
    *,
    to: str,
    subject: str,
    body: str,
    attachments: list[dict[str, str]],
) -> str:
    preview = body.strip()
    if len(preview) > 500:
        preview = preview[:497] + "..."
    attachments_block = "Attachments:\n\n"
    if attachments:
        attachments_lines = [
            f"* {attachment['document_type'].title()} ({attachment['owner']})"
            for attachment in attachments
        ]
        attachments_block += "\n".join(attachments_lines)
    else:
        attachments_block += "* None"
    return (
        "Confirm email send:\n"
        f"To: {to}\n"
        f"Subject: {subject}\n"
        f"Body:\n\n{preview}\n\n"
        f"{attachments_block}\n\n"
        "Reply with /confirm to send or /cancel to abort."
    )


def send_email_via_gmail(
    *,
    to: str,
    subject: str,
    body: str,
    attachments: list[dict[str, str]],
    credentials_file: str,
    token_file: str,
) -> str:
    creds = _load_credentials(credentials_file=credentials_file, token_file=token_file)
    try:
        service = build("gmail", "v1", credentials=creds)
        message = MIMEMultipart()
        message["To"] = to
        message["Subject"] = subject
        message.attach(MIMEText(body, "plain"))

        attachment_names: list[str] = []
        for attachment in attachments:
            attachment_path = Path(attachment["path"])
            with attachment_path.open("rb") as handle:
                part = MIMEApplication(handle.read(), _subtype="pdf")
            filename = attachment.get("filename") or attachment_path.name
            part.add_header("Content-Disposition", "attachment", filename=filename)
            message.attach(part)
            attachment_names.append(filename)

        encoded_message = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")
        result = (
            service.users()
            .messages()
            .send(userId="me", body={"raw": encoded_message})
            .execute()
        )
        message_id = result["id"]
        LOGGER.info(
            "Email sent successfully",
            extra={
                "message_id": message_id,
                "to": to,
                "attachments": attachment_names,
            },
        )
        return message_id
    except HttpError as exc:
        LOGGER.exception("Gmail API error during send")
        raise EmailToolError(f"Gmail API error: {exc}") from exc
    except OSError as exc:
        LOGGER.exception("Attachment file error during send")
        raise EmailToolError("Attachment error: document not found.") from exc


def _load_credentials(*, credentials_file: str, token_file: str) -> Credentials:
    creds = None
    try:
        creds = Credentials.from_authorized_user_file(token_file, SCOPES)
    except FileNotFoundError:
        LOGGER.info("OAuth token file not found; a browser flow will be required")
    except ValueError as exc:
        LOGGER.warning("Existing token file is invalid", extra={"error": str(exc)})

    if creds and creds.expired and creds.refresh_token:
        LOGGER.info("Refreshing Gmail OAuth token")
        creds.refresh(Request())

    if not creds or not creds.valid:
        LOGGER.info("Starting Gmail OAuth flow")
        flow = InstalledAppFlow.from_client_secrets_file(credentials_file, SCOPES)
        creds = flow.run_local_server(port=0)
        with open(token_file, "w", encoding="utf-8") as token_handle:
            token_handle.write(creds.to_json())

    return creds
