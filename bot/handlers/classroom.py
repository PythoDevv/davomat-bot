from aiogram import Router, F
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

import models
from i18n import t
from bot import dispatcher as D
from bot.states import CreateClassroom

router = Router()


def class_menu(lang: str, cid: int, is_owner: bool) -> InlineKeyboardMarkup:
    rows = []
    if is_owner:
        rows += [
            [InlineKeyboardButton(text=t(lang, "attendance.start"), callback_data=f"start_lesson:{cid}")],
            [InlineKeyboardButton(text=t(lang, "attendance.stats"), callback_data=f"stats:{cid}")],
            [InlineKeyboardButton(text="✉️", callback_data=f"msg:{cid}"),
             InlineKeyboardButton(text="👥", callback_data=f"members:{cid}"),
             InlineKeyboardButton(text="🔗", callback_data=f"share:{cid}")],
        ]
    return InlineKeyboardMarkup(
        inline_keyboard=rows or [[InlineKeyboardButton(text="—", callback_data="noop")]])


@router.callback_query(F.data == "create_classroom")
async def create_start(cb: CallbackQuery, state: FSMContext):
    await state.set_state(CreateClassroom.title)
    await cb.message.answer("Darsxona nomini yuboring:")


@router.message(CreateClassroom.title)
async def create_finish(msg: Message, state: FSMContext):
    await state.clear()
    c = await models.create_classroom(msg.from_user.id, msg.text.strip()[:100])
    link = f"https://t.me/{D.BOT_USERNAME}?start=join_{c['code']}"
    await msg.answer(f"✅ {c['title']}\n🔗 {link}")


@router.callback_query(F.data == "my_classrooms")
async def my_classrooms(cb: CallbackQuery):
    owned = await models.owned_classrooms(cb.from_user.id)
    joined = await models.joined_classrooms(cb.from_user.id)
    rows = [[InlineKeyboardButton(text=f"👑 {c['title']}", callback_data=f"open_class:{c['id']}")] for c in owned]
    rows += [[InlineKeyboardButton(text=f"🎓 {c['title']}", callback_data=f"open_class:{c['id']}")] for c in joined]
    await cb.message.answer("📚", reply_markup=InlineKeyboardMarkup(
        inline_keyboard=rows or [[InlineKeyboardButton(text="—", callback_data="noop")]]))


@router.callback_query(F.data.startswith("open_class:"))
async def open_class(cb: CallbackQuery):
    cid = int(cb.data.split(":")[1])
    c = await models.get_classroom(cid)
    lang = await D.lang_of(cb.from_user.id)
    is_owner = c and c["owner_id"] == cb.from_user.id
    await cb.message.answer(f"📘 {c['title']} ({c['member_count']})",
                            reply_markup=class_menu(lang, cid, is_owner))


@router.callback_query(F.data.startswith("members:"))
async def members(cb: CallbackQuery):
    cid = int(cb.data.split(":")[1])
    ms = await models.classroom_members(cid)
    text = "👥 " + "\n".join(f"• {m['full_name']}" for m in ms) if ms else "—"
    await cb.message.answer(text[:4000])


@router.callback_query(F.data.startswith("share:"))
async def share(cb: CallbackQuery):
    cid = int(cb.data.split(":")[1])
    c = await models.get_classroom(cid)
    await cb.message.answer(f"🔗 https://t.me/{D.BOT_USERNAME}?start=join_{c['code']}")


@router.callback_query(F.data == "noop")
async def noop(cb: CallbackQuery):
    await cb.answer()
