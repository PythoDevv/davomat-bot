import asyncio
import contextlib

from fastapi import FastAPI, Request, HTTPException
from fastapi.staticfiles import StaticFiles
from aiogram.types import Update
import uvicorn

from config import settings
import database
import i18n
from bot.dispatcher import bot, dp, load_username
from web.api import api
import web.i18n_routes  # noqa: F401  (registers /api/i18n on the same router)

app = FastAPI()
app.include_router(api)

_poller: asyncio.Task | None = None


@app.on_event("startup")
async def on_startup():
    i18n.compile_all()
    await database.init_pool()
    await database.init_schema()
    await load_username()
    if settings.mode == "webhook":
        await bot.set_webhook(
            f"{settings.webhook_url}/webhook/{settings.webhook_secret}",
            drop_pending_updates=True)
    else:
        await bot.delete_webhook(drop_pending_updates=True)
        global _poller
        _poller = asyncio.create_task(dp.start_polling(bot, handle_signals=False))


@app.on_event("shutdown")
async def on_shutdown():
    if _poller:
        _poller.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await _poller
    await database.close_pool()
    await bot.session.close()


@app.post("/webhook/{secret}")
async def webhook(secret: str, request: Request):
    if secret != settings.webhook_secret:
        raise HTTPException(403)
    await dp.feed_update(bot, Update.model_validate(await request.json(), context={"bot": bot}))
    return {"ok": True}


# Static mount MUST stay last so /webhook and /api match first.
app.mount("/", StaticFiles(directory="static", html=True), name="static")


if __name__ == "__main__":
    uvicorn.run("main:app", host=settings.host, port=settings.port, reload=False)
