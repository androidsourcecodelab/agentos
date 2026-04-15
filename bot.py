import asyncio
import logging
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from config import Settings
from llm import LLMError, call_ollama_for_intent
from tools.document import (
    DocumentRecord,
    DocumentToolError,
    DocumentVault,
    build_document_confirmation_message,
    get_document_file,
    resolve_documents,
)
from tools.email import (
    EmailToolError,
    build_confirmation_message,
    is_valid_email,
    send_email_via_gmail,
)


LOGGER = logging.getLogger(__name__)
DOCUMENT_KEYWORDS = ("aadhaar", "adhaar")
DOCUMENT_VERBS = ("send", "show", "get", "retrieve")


@dataclass
class PendingAction:
    action: str
    payload: dict[str, Any]
    created_at: float


def validate_intent(
    data: dict[str, Any], vault: DocumentVault
) -> tuple[bool, str, dict[str, Any] | None]:
    action = data.get("action")
    if action == "send_email":
        allowed_keys = {"action", "to", "subject", "body", "attachments"}
        if not set(data.keys()).issubset(allowed_keys) or not {
            "action",
            "to",
            "subject",
            "body",
        }.issubset(data.keys()):
            return (
                False,
                "Intent JSON must contain action, to, subject, body, with optional attachments.",
                None,
            )
        if not isinstance(data["to"], str) or not is_valid_email(data["to"]):
            return False, "Recipient email is invalid.", None
        if not isinstance(data["subject"], str) or not data["subject"].strip():
            return False, "Subject is required.", None
        if not isinstance(data["body"], str) or not data["body"].strip():
            return False, "Body is required.", None
        attachments = data.get("attachments", [])
        if not isinstance(attachments, list):
            return False, "Attachments must be a list.", None
        try:
            records = resolve_documents(attachments, vault)
        except DocumentToolError as exc:
            return False, str(exc), None
        return True, "", {
            "to": data["to"].strip(),
            "subject": data["subject"].strip(),
            "body": data["body"].strip(),
            "attachments": [
                {
                    "document_type": record.document_type,
                    "owner": record.owner,
                }
                for record in records
            ],
        }

    if action == "get_document":
        required_keys = {"action", "document_type", "owner"}
        if set(data.keys()) != required_keys:
            return (
                False,
                "Intent JSON must contain exactly: action, document_type, owner.",
                None,
            )
        if not isinstance(data["document_type"], str) or not data["document_type"].strip():
            return False, "Document type is required.", None
        if not isinstance(data["owner"], str) or not data["owner"].strip():
            return False, "Document owner is required.", None
        try:
            record = vault.resolve_document(
                document_type=data["document_type"],
                owner=data["owner"],
            )
        except DocumentToolError as exc:
            return False, str(exc), None
        return True, "", {
            "document_type": record.document_type,
            "owner": record.owner,
            "document_key": record.key,
        }

    if action == "none" and set(data.keys()) == {"action"}:
        return False, "Request was unclear or unsupported.", None

    return False, "Unsupported action.", None


def recover_intent_from_text(
    user_text: str, vault: DocumentVault
) -> tuple[bool, str, dict[str, Any] | None, dict[str, Any] | None]:
    normalized = re.sub(r"\s+", " ", user_text.strip().lower())
    if not normalized:
        return False, "", None, None

    has_document_keyword = any(keyword in normalized for keyword in DOCUMENT_KEYWORDS)
    has_document_noun = "document" in normalized or "pdf" in normalized
    starts_with_document_verb = any(normalized.startswith(f"{verb} ") for verb in DOCUMENT_VERBS)

    if not has_document_keyword:
        return False, "", None, None

    if not (has_document_noun or starts_with_document_verb):
        return False, "", None, None

    owner = "self" if " my " in f" {normalized} " else ""
    if not owner:
        return False, "", None, None

    fallback_intent = {
        "action": "get_document",
        "document_type": "aadhaar",
        "owner": owner,
    }
    is_valid, error_message, payload = validate_intent(fallback_intent, vault)
    return is_valid, error_message, payload, fallback_intent


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _ensure_authorized(
        update, context.bot_data["settings"].authorized_telegram_user_id
    ):
        return
    await update.message.reply_text(
        "Send a plain-language request to send an email or retrieve a document. I will extract intent, validate it, and ask for confirmation before executing."
    )


async def confirm_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: Settings = context.bot_data["settings"]
    if not await _ensure_authorized(update, settings.authorized_telegram_user_id):
        return

    pending: PendingAction | None = context.user_data.get("pending_action")
    if pending is None:
        await update.message.reply_text("No pending action to confirm.")
        return

    if time.time() - pending.created_at > settings.confirmation_timeout_seconds:
        context.user_data.pop("pending_action", None)
        await update.message.reply_text("Pending action expired. Please submit the request again.")
        return

    if pending.action == "send_email":
        vault: DocumentVault = context.bot_data["document_vault"]
        try:
            attachment_records = resolve_documents(
                pending.payload["attachments"], vault
            )
            message_id = await asyncio.to_thread(
                send_email_via_gmail,
                to=pending.payload["to"],
                subject=pending.payload["subject"],
                body=pending.payload["body"],
                attachments=[
                    {
                        "document_type": record.document_type,
                        "owner": record.owner,
                        "path": str(record.path),
                        "filename": record.path.name,
                    }
                    for record in attachment_records
                ],
                credentials_file=settings.gmail_credentials_file,
                token_file=settings.gmail_token_file,
            )
        except (EmailToolError, DocumentToolError) as exc:
            LOGGER.exception("Failed to send email")
            await update.message.reply_text(f"Failed to send email: {exc}")
            return

        context.user_data.pop("pending_action", None)
        await update.message.reply_text(
            f"Email sent successfully. Gmail message id: {message_id}"
        )
        return

    if pending.action == "get_document":
        vault: DocumentVault = context.bot_data["document_vault"]
        try:
            record = vault.resolve_document(
                document_type=pending.payload["document_type"],
                owner=pending.payload["owner"],
            )
            document_path, filename = await asyncio.to_thread(get_document_file, record)
            await _send_document_reply(
                update=update,
                document_path=document_path,
                filename=filename,
                record=record,
            )
        except DocumentToolError as exc:
            LOGGER.exception("Failed to retrieve document")
            await update.message.reply_text(f"Failed to retrieve document: {exc}")
            return

        context.user_data.pop("pending_action", None)
        return

    context.user_data.pop("pending_action", None)
    await update.message.reply_text("Pending action type is unsupported.")


async def cancel_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _ensure_authorized(
        update, context.bot_data["settings"].authorized_telegram_user_id
    ):
        return
    if context.user_data.pop("pending_action", None) is None:
        await update.message.reply_text("No pending action to cancel.")
        return
    await update.message.reply_text("Pending action canceled.")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: Settings = context.bot_data["settings"]
    if not await _ensure_authorized(update, settings.authorized_telegram_user_id):
        return

    if not update.message or not update.message.text:
        return

    user_text = update.message.text.strip()
    LOGGER.info("Received authorized Telegram message")

    try:
        intent = await asyncio.to_thread(
            call_ollama_for_intent,
            user_message=user_text,
            ollama_url=settings.ollama_url,
            model=settings.ollama_model,
            max_retries=settings.llm_max_retries,
        )
    except LLMError as exc:
        LOGGER.exception("Intent extraction failed")
        await update.message.reply_text(f"Could not extract valid intent JSON: {exc}")
        return

    is_valid, error_message, payload = validate_intent(
        intent, context.bot_data["document_vault"]
    )
    if not is_valid:
        LOGGER.warning("Intent validation failed", extra={"intent": intent, "error": error_message})
        (
            recovered_valid,
            recovered_error,
            recovered_payload,
            recovered_intent,
        ) = recover_intent_from_text(user_text, context.bot_data["document_vault"])
        if not recovered_valid:
            await update.message.reply_text(f"Intent rejected: {error_message}")
            return
        LOGGER.info("Recovered intent from user text", extra={"intent": recovered_intent})
        intent = recovered_intent or intent
        payload = recovered_payload

    pending = PendingAction(
        action=intent["action"],
        payload=payload or {},
        created_at=time.time(),
    )
    context.user_data["pending_action"] = pending
    LOGGER.info("Stored pending action awaiting confirmation", extra={"action": pending.action})

    if pending.action == "send_email":
        await update.message.reply_text(
            build_confirmation_message(
                to=pending.payload["to"],
                subject=pending.payload["subject"],
                body=pending.payload["body"],
                attachments=pending.payload["attachments"],
            )
        )
        return

    if pending.action == "get_document":
        await update.message.reply_text(
            build_document_confirmation_message(
                document_type=pending.payload["document_type"],
                owner=pending.payload["owner"],
            )
        )
        return

    context.user_data.pop("pending_action", None)
    await update.message.reply_text("Intent type is unsupported.")


async def _ensure_authorized(update: Update, authorized_user_id: int) -> bool:
    if not update.effective_user or update.effective_user.id != authorized_user_id:
        LOGGER.warning(
            "Rejected unauthorized Telegram access",
            extra={"user_id": getattr(update.effective_user, "id", None)},
        )
        if update.message:
            await update.message.reply_text("Unauthorized.")
        return False
    return True


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    LOGGER.exception("Unhandled application error", exc_info=context.error)


async def _send_document_reply(
    *,
    update: Update,
    document_path: Path,
    filename: str,
    record: DocumentRecord,
) -> None:
    with document_path.open("rb") as handle:
        await update.message.reply_document(
            document=handle,
            filename=filename,
            caption=f"{record.document_type.title()} document for {record.owner}",
        )


def build_application(settings: Settings) -> Application:
    application = Application.builder().token(settings.telegram_bot_token).build()
    application.bot_data["settings"] = settings
    application.bot_data["document_vault"] = DocumentVault(settings.vault_index_file)
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("confirm", confirm_command))
    application.add_handler(CommandHandler("cancel", cancel_command))
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message)
    )
    application.add_error_handler(error_handler)
    return application
