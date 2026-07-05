"""Plain polling entry point — bot only, no FastAPI, no WebApp.

Run: `python run_polling.py`
Needs only BOT_TOKEN + DATABASE_URL in .env. WebApp is not started and not
required. Use main.py instead if you want the WebApp / webhook server.
"""
import asyncio

import database
import i18n
from bot.dispatcher import bot, dp, load_username


async def main():
    i18n.compile_all()
    await database.init_pool()
    await database.init_schema()
    await load_username()
    await bot.delete_webhook(drop_pending_updates=True)
    print("Bot polling ishga tushdi. To'xtatish: Ctrl-C")
    await dp.start_polling(bot)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        print("To'xtatildi")
