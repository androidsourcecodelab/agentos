import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any


LOGGER = logging.getLogger(__name__)


class DocumentToolError(Exception):
    pass


@dataclass(frozen=True)
class DocumentRecord:
    key: str
    document_type: str
    owner: str
    path: Path


class DocumentVault:
    def __init__(self, index_path: str) -> None:
        self._index_path = Path(index_path).resolve()
        self._project_root = self._index_path.parent.resolve()
        self._vault_root = (self._project_root / "vault").resolve()
        self._records = self._load_index()

    def resolve_document(self, *, document_type: str, owner: str) -> DocumentRecord:
        normalized_type = document_type.strip().lower()
        normalized_owner = owner.strip().lower()

        for key, record in self._records.items():
            if (
                record.document_type.lower() == normalized_type
                and record.owner.lower() == normalized_owner
            ):
                LOGGER.info(
                    "Resolved document request",
                    extra={"document_type": normalized_type, "owner": normalized_owner},
                )
                return DocumentRecord(
                    key=key,
                    document_type=record.document_type,
                    owner=record.owner,
                    path=record.path,
                )

        raise DocumentToolError("Requested document was not found in vault index.")

    def _load_index(self) -> dict[str, DocumentRecord]:
        try:
            raw_index = json.loads(self._index_path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise DocumentToolError(
                f"Vault index file not found: {self._index_path}"
            ) from exc
        except json.JSONDecodeError as exc:
            raise DocumentToolError(
                f"Vault index file is not valid JSON: {self._index_path}"
            ) from exc

        if not isinstance(raw_index, dict):
            raise DocumentToolError("Vault index must be a JSON object.")

        records: dict[str, DocumentRecord] = {}
        for key, entry in raw_index.items():
            if not isinstance(entry, dict):
                raise DocumentToolError(f"Vault entry {key} must be a JSON object.")

            document_type = entry.get("type")
            owner = entry.get("owner")
            relative_path = entry.get("path")
            if not all(isinstance(value, str) and value.strip() for value in [document_type, owner, relative_path]):
                raise DocumentToolError(f"Vault entry {key} is missing required fields.")

            candidate_path = (self._project_root / relative_path).resolve()
            if self._vault_root not in candidate_path.parents:
                raise DocumentToolError(
                    f"Vault entry {key} points outside the vault directory."
                )
            if candidate_path.suffix.lower() != ".pdf":
                raise DocumentToolError(f"Vault entry {key} must reference a PDF file.")

            records[key] = DocumentRecord(
                key=key,
                document_type=document_type.strip(),
                owner=owner.strip(),
                path=candidate_path,
            )

        LOGGER.info("Loaded vault index", extra={"document_count": len(records)})
        return records


def build_document_confirmation_message(*, document_type: str, owner: str) -> str:
    return (
        "Retrieve document:\n"
        f"Type: {document_type.title()}\n"
        f"Owner: {owner}\n\n"
        "Reply /confirm to proceed or /cancel to abort."
    )


def get_document_file(record: DocumentRecord) -> tuple[Path, str]:
    if not record.path.is_file():
        LOGGER.warning(
            "Mapped document file is missing",
            extra={
                "document_type": record.document_type,
                "owner": record.owner,
                "path": str(record.path),
            },
        )
        raise DocumentToolError("Document not found.")

    LOGGER.info(
        "Document access granted",
        extra={"document_type": record.document_type, "owner": record.owner},
    )
    filename = f"{record.document_type.lower()}_{record.owner.lower()}.pdf"
    return record.path, filename


def resolve_documents(attachments: list[dict[str, Any]], vault: DocumentVault) -> list[DocumentRecord]:
    records: list[DocumentRecord] = []

    for attachment in attachments:
        if not isinstance(attachment, dict):
            raise DocumentToolError("Attachment entries must be JSON objects.")

        if set(attachment.keys()) != {"document_type", "owner"}:
            raise DocumentToolError(
                "Each attachment must contain exactly document_type and owner."
            )

        document_type = attachment.get("document_type")
        owner = attachment.get("owner")
        if not isinstance(document_type, str) or not document_type.strip():
            raise DocumentToolError("Attachment document type is required.")
        if not isinstance(owner, str) or not owner.strip():
            raise DocumentToolError("Attachment owner is required.")

        record = vault.resolve_document(document_type=document_type, owner=owner)
        get_document_file(record)
        records.append(record)

    return records
