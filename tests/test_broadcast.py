import pytest

import broadcast
from aiogram.exceptions import TelegramForbiddenError


@pytest.mark.asyncio
async def test_send_to_counts_delivered_and_skips_blocked(monkeypatch):
    async def fake_send(uid, text, reply_markup=None):
        if uid == 2:
            raise TelegramForbiddenError(method=None, message="blocked")
        return True

    monkeypatch.setattr(broadcast.bot, "send_message", fake_send)
    delivered = await broadcast.send_to([1, 2, 3], "hi")
    assert delivered == 2      # user 2 blocked the bot
