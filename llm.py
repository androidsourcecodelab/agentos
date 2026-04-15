import json
import logging
from typing import Any

import requests


LOGGER = logging.getLogger(__name__)


SYSTEM_PROMPT = """
You are a strict intent extraction service.
You never execute tools.
You only return a single JSON object and nothing else.

Allowed schemas:
{
  "action": "send_email",
  "to": "recipient@example.com",
  "subject": "short subject",
  "body": "email body text",
  "attachments": [
    {
      "document_type": "aadhaar",
      "owner": "self"
    }
  ]
}

{
  "action": "get_document",
  "document_type": "aadhaar",
  "owner": "self"
}

{
  "action": "none"
}

Rules:
- If the user is asking to send an email, set action to "send_email".
- If the user is asking to retrieve a document, set action to "get_document".
- Requests like "send my aadhaar document", "show my aadhaar", "get my aadhaar", or "retrieve my aadhaar" mean get_document, not send_email.
- Treat common spelling variants like "adhaar" as "aadhaar".
- If the user says "my" for a document owner, use owner "self".
- Use "none" if the request is unclear, unsupported, or missing critical details.
- If required email details are missing, still return valid JSON with empty strings for missing fields.
- For send_email, attachments is optional but should always be present as a JSON array. Use [] if there are no attachments.
- Each attachment item must contain only document_type and owner.
- If required document details are missing, use empty strings for missing fields in the get_document schema.
- Do not include markdown, explanations, code fences, or extra keys.
- Output must be valid JSON.
""".strip()


class LLMError(Exception):
    pass


def call_ollama_for_intent(
    *,
    user_message: str,
    ollama_url: str,
    model: str,
    max_retries: int,
    timeout_seconds: int = 30,
) -> dict[str, Any]:
    last_error: Exception | None = None

    for attempt in range(1, max_retries + 2):
        LOGGER.info("Calling Ollama for intent extraction", extra={"attempt": attempt})
        try:
            raw_text = _generate(
                user_message=user_message,
                ollama_url=ollama_url,
                model=model,
                timeout_seconds=timeout_seconds,
            )
            return _parse_json(raw_text)
        except (requests.RequestException, json.JSONDecodeError, LLMError) as exc:
            last_error = exc
            LOGGER.warning(
                "LLM call or parse failed",
                extra={"attempt": attempt, "error": str(exc)},
            )

    raise LLMError(f"Unable to obtain valid JSON from Ollama: {last_error}")


def _generate(
    *,
    user_message: str,
    ollama_url: str,
    model: str,
    timeout_seconds: int,
) -> str:
    prompt = f"{SYSTEM_PROMPT}\n\nUser request:\n{user_message}"
    response = requests.post(
        ollama_url,
        json={
            "model": model,
            "prompt": prompt,
            "stream": False,
            "format": "json",
        },
        timeout=timeout_seconds,
    )
    response.raise_for_status()
    payload = response.json()
    text = payload.get("response", "").strip()
    if not text:
        raise LLMError("Empty response from Ollama")
    LOGGER.debug("Raw Ollama response received", extra={"response": text})
    return text


def _parse_json(text: str) -> dict[str, Any]:
    data = json.loads(text)
    if not isinstance(data, dict):
        raise LLMError("LLM output was not a JSON object")
    return data
