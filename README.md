# Secure Telegram Webhook Agent

Minimal Python project implementing a secure local agent workflow:

`Telegram webhook -> FastAPI -> python-telegram-bot -> local Mistral via Ollama -> structured JSON intent -> validation -> confirmation -> tool execution`

The LLM never executes tools directly. It only returns structured JSON. A separate validation and tool layer controls email sending and document retrieval.

## Architecture

Supported actions:

- `send_email`
- `get_document`
- `none`

Current `send_email` intent shape:

```json
{
  "action": "send_email",
  "to": "alice@example.com",
  "subject": "Meeting update",
  "body": "Hi Alice, the meeting has moved to 3 PM.",
  "attachments": [
    {
      "document_type": "aadhaar",
      "owner": "self"
    }
  ]
}
```

Current `get_document` intent shape:

```json
{
  "action": "get_document",
  "document_type": "aadhaar",
  "owner": "self"
}
```

Unclear or unsupported requests should produce:

```json
{
  "action": "none"
}
```

## Security Model

- Only one authorized Telegram user ID is allowed.
- The LLM has no direct filesystem access.
- The LLM has no shell or arbitrary command execution path.
- All tool execution happens only after strict validation.
- Email sending always requires `/confirm`.
- Document retrieval always requires `/confirm`.
- Document access is restricted to entries in `vault_index.json`.
- No dynamic file paths are accepted from the LLM.
- Vault paths are checked to stay within `vault/`.

## File Structure

```text
.
├── bot.py
├── config.py
├── llm.py
├── main.py
├── requirements.txt
├── test_gmail.py
├── vault_index.json
├── tools
│   ├── document.py
│   └── email.py
└── vault
```

## How It Works

1. Telegram receives a message from the authorized user.
2. Telegram sends the update JSON to `POST /webhook`.
3. FastAPI converts the payload into `telegram.Update` and passes it into `application.process_update(...)`.
4. The handler layer sends the text to Ollama with a strict JSON-only prompt.
5. If Ollama returns invalid JSON, the app retries a limited number of times.
6. The JSON is validated against allowed action schemas.
7. For document references, attachments are resolved only through `vault_index.json`.
8. The app stores a pending action and asks the user to confirm.
9. Only after `/confirm` does the tool layer execute the action.

## Setup

### 1. Create a Virtual Environment

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Telegram Bot Setup

1. Open Telegram and talk to `@BotFather`.
2. Run `/newbot` and create a bot.
3. Save the bot token.
4. Find your Telegram user ID, for example via `@userinfobot`.
5. Export the values:

```bash
export TELEGRAM_BOT_TOKEN="your_bot_token"
export AUTHORIZED_USER_ID="123456789"
```

`AUTHORIZED_TELEGRAM_USER_ID` is still accepted for backward compatibility, but `AUTHORIZED_USER_ID` is the preferred name.

### 3. Gmail OAuth Setup

1. Open Google Cloud Console.
2. Create or select a project.
3. Enable the Gmail API.
4. Configure the OAuth consent screen.
5. Create an OAuth client ID for a Desktop app.
6. Download the OAuth client JSON.
7. Place it in the project root as `credentials.json`, or set a custom path.

```bash
export GMAIL_CREDENTIALS_FILE="credentials.json"
export GMAIL_TOKEN_FILE="token.json"
```

On first successful email confirmation, the app opens a local browser OAuth flow and stores the resulting token in `token.json`.

### 4. Ollama Setup

1. Install Ollama.
2. Pull Mistral locally:

```bash
ollama pull mistral
```

3. Start the Ollama service if needed.
4. Export overrides if you want:

```bash
export OLLAMA_URL="http://127.0.0.1:11434/api/generate"
export OLLAMA_MODEL="mistral"
```

### 5. Vault Setup

Create a `vault/` folder and keep your PDF documents there. Map them in `vault_index.json`.

Example:

```json
{
  "aadhaar_self": {
    "type": "aadhaar",
    "owner": "self",
    "path": "vault/aadhaar_self.pdf"
  },
  "aadhaar_wife": {
    "type": "aadhaar",
    "owner": "wife",
    "path": "vault/aadhaar_wife.pdf"
  }
}
```

Only documents present in this file can be retrieved or attached to email.

### 6. Telegram Webhook Setup

Set your Telegram bot webhook to the public HTTPS URL that points to this app:

```bash
curl -X POST "https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/setWebhook" \
  -d "url=https://your-domain.example/webhook"
```

Telegram requires a reachable HTTPS endpoint for webhooks.

## Run

```bash
uvicorn main:app --host 0.0.0.0 --port 8000
```

## Telegram Examples

Send a normal email:

```text
Send an email to person@gmail.com with subject hello and body world
```

Send an email with attachment:

```text
Send an email to person@gmail.com with subject As aadhaar and body here is my aadhaar enclosed. Attach aadhaar for self.
```

Retrieve a document:

```text
Send my aadhaar document
```

Example confirmation for email with attachment:

```text
Confirm email send:
To: person@gmail.com
Subject: As aadhaar
Body:

here is my aadhaar enclosed.

Attachments:

* Aadhaar (self)

Reply with /confirm to send or /cancel to abort.
```

Example confirmation for document retrieval:

```text
Retrieve document:
Type: Aadhaar
Owner: self

Reply /confirm to proceed or /cancel to abort.
```

## Environment Variables

```bash
export TELEGRAM_BOT_TOKEN="..."
export AUTHORIZED_USER_ID="..."
export OLLAMA_URL="http://127.0.0.1:11434/api/generate"
export OLLAMA_MODEL="mistral"
export GMAIL_CREDENTIALS_FILE="credentials.json"
export GMAIL_TOKEN_FILE="token.json"
export VAULT_INDEX_FILE="vault_index.json"
export CONFIRMATION_TIMEOUT_SECONDS="300"
export LLM_MAX_RETRIES="2"
export LOG_LEVEL="INFO"
```

## Notes

- `attachments` is optional for `send_email`; if omitted, validation treats it as an empty list.
- Any invalid attachment causes the full email request to fail validation.
- Gmail OAuth token storage is outside the LLM and tool-selection surface.
- The project includes `test_gmail.py` as a standalone Gmail send test script.
- The Telegram bot runs in webhook mode, not polling mode.
