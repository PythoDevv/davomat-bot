from aiogram import Router, F
from aiogram.filters import CommandStart, CommandObject
from aiogram.types import Message, CallbackQuery

import models
from bot.dispatcher import is_admin, lang_of
from bot.keyboards import main_menu, language_menu

router = Router()


async def _show_menu(msg: Message):
    lang = await lang_of(msg.chat.id)
    await msg.answer("👋", reply_markup=main_menu(lang, is_admin(msg.chat.id)))


@router.message(CommandStart(deep_link=True))
async def start_deeplink(msg: Message, command: CommandObject):
    await models.upsert_user(msg.from_user.id, msg.from_user.full_name, msg.from_user.username)
    payload = command.args or ""
    if payload.startswith("join_"):
        code = payload[5:]
        c = await models.get_classroom_by_code(code)
        if c:
            joined = await models.join_classroom(c["id"], msg.from_user.id)
            await msg.answer(("✅ " if joined else "ℹ️ ") + c["title"])
    await _show_menu(msg)


@router.message(CommandStart())
async def start(msg: Message):
    await models.upsert_user(msg.from_user.id, msg.from_user.full_name, msg.from_user.username)
    await _show_menu(msg)


@router.callback_query(F.data == "language")
async def language(cb: CallbackQuery):
    await cb.message.edit_text("🌍", reply_markup=language_menu())


@router.callback_query(F.data.startswith("setlang:"))
async def setlang(cb: CallbackQuery):
    lang = cb.data.split(":")[1]
    await models.set_language(cb.from_user.id, lang)
    await cb.message.edit_text("✅", reply_markup=main_menu(lang, is_admin(cb.from_user.id)))
