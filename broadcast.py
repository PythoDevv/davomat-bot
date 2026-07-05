import asyncio

from aiogram.exceptions import TelegramRetryAfter, TelegramForbiddenError, TelegramBadRequest

from bot.dispatcher import bot

# ponytail: in-process semaphore + sleep respects Telegram's ~30 msg/s.
# Redis-backed queue is the named upgrade path when one process can't keep up.
_RATE = 25          # messages per second budget
_sem = asyncio.Semaphore(_RATE)


async def _one(uid: int, text: str, reply_markup) -> bool:
    async with _sem:
        try:
            await bot.send_message(uid, text, reply_markup=reply_markup)
            return True
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
            return await _one(uid, text, reply_markup)
        except (TelegramForbiddenError, TelegramBadRequest):
            return False
        finally:
            await asyncio.sleep(1 / _RATE)


async def send_to(user_ids: list[int], text: str, reply_markup=None) -> int:
    results = await asyncio.gather(*(_one(u, text, reply_markup) for u in user_ids))
    return sum(results)
