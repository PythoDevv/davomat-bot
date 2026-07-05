from aiogram import Router, F
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

import models

router = Router()


@router.callback_query(F.data == "guide")
async def guide_list(cb: CallbackQuery):
    items = await models.list_guide()
    rows = [[InlineKeyboardButton(text=g["title"], callback_data=f"guide_item:{g['id']}")] for g in items]
    await cb.message.answer("📖", reply_markup=InlineKeyboardMarkup(
        inline_keyboard=rows or [[InlineKeyboardButton(text="—", callback_data="noop")]]))


@router.callback_query(F.data.startswith("guide_item:"))
async def guide_item(cb: CallbackQuery):
    g = await models.get_guide(int(cb.data.split(":")[1]))
    if not g:
        return await cb.answer("—")
    if g["media_file_id"]:
        await cb.message.answer_photo(
            g["media_file_id"], caption=f"*{g['title']}*\n\n{g['content']}", parse_mode="Markdown")
    else:
        await cb.message.answer(f"*{g['title']}*\n\n{g['content']}", parse_mode="Markdown")
