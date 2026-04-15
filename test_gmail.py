import base64
from email.mime.text import MIMEText

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError


SCOPES = ["https://www.googleapis.com/auth/gmail.send"]
CREDENTIALS_FILE = "credentials.json"
TOKEN_FILE = "token.json"
TO_EMAIL = "person@gmail.com"
SUBJECT = "hello"
BODY = "world"


def load_credentials() -> Credentials:
    creds = None

    try:
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
    except FileNotFoundError:
        creds = None
    except Exception:
        creds = None

    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())

    if not creds or not creds.valid:
        flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
        creds = flow.run_local_server(port=0)
        with open(TOKEN_FILE, "w", encoding="utf-8") as token_file:
            token_file.write(creds.to_json())

    return creds


def create_message(to_email: str, subject: str, body: str) -> dict[str, str]:
    message = MIMEText(body)
    message["to"] = to_email
    message["subject"] = subject

    encoded_message = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")
    return {"raw": encoded_message}


def main() -> None:
    try:
        creds = load_credentials()
        service = build("gmail", "v1", credentials=creds)
        message = create_message(TO_EMAIL, SUBJECT, BODY)
        result = (
            service.users()
            .messages()
            .send(userId="me", body=message)
            .execute()
        )
        print(f"Email sent successfully: {result['id']}")
    except (HttpError, OSError, ValueError, Exception) as exc:
        print(f"Failed to send email: {exc}")


if __name__ == "__main__":
    main()
