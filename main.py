from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from telegram import Update

from bot import build_application
from config import Settings, configure_logging


settings = Settings.from_env()
configure_logging(settings.log_level)
telegram_application = build_application(settings)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await telegram_application.initialize()
    await telegram_application.start()
    app.state.telegram_application = telegram_application
    try:
        yield
    finally:
        await telegram_application.stop()
        await telegram_application.shutdown()


app = FastAPI(lifespan=lifespan)


@app.post("/webhook")
async def telegram_webhook(request: Request) -> dict[str, str]:
    payload = await request.json()

    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Invalid Telegram update payload.")

    update = Update.de_json(payload, telegram_application.bot)
    if update is None:
        raise HTTPException(status_code=400, detail="Unable to parse Telegram update.")

    await telegram_application.process_update(update)
    return {"status": "ok"}
