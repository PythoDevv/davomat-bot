from aiogram import Router, F
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

import models
import broadcast
from i18n import t
from bot import dispatcher as D

router = Router()


@router.callback_query(F.data.startswith("start_lesson:"))
async def start_lesson(cb: CallbackQuery):
    cid = int(cb.data.split(":")[1])
    c = await models.get_classroom(cid)
    if not c or c["owner_id"] != cb.from_user.id:
        return await cb.answer("⛔", show_alert=True)
    s = await models.start_session(cid, cb.from_user.id)
    members = await models.classroom_members(cid)
    # each member is messaged in their own language
    for m in members:
        lang = m["language"] or D.settings.default_lang
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text=t(lang, "attendance.confirm"), callback_data=f"confirm:{s['id']}")]])
        await broadcast.send_to([m["tg_id"]], t(lang, "attendance.broadcast"), kb)
    await cb.answer("▶️ ✅")


@router.callback_query(F.data.startswith("confirm:"))
async def confirm(cb: CallbackQuery):
    sid = int(cb.data.split(":")[1])
    lang = await D.lang_of(cb.from_user.id)
    newly = await models.confirm(sid, cb.from_user.id)
    await cb.answer(t(lang, "attendance.confirmed"), show_alert=not newly)


@router.callback_query(F.data.startswith("stats:"))
async def stats(cb: CallbackQuery):
    cid = int(cb.data.split(":")[1])
    s = await models.open_session(cid)
    if not s:
        return await cb.answer("—", show_alert=True)
    st = await models.session_stats(s["id"])
    absent = await models.absent_members(s["id"])
    lines = "\n".join(f"• {a['full_name']}" for a in absent[:50])
    await cb.message.answer(
        f"📊 Darsda: {st['present']} | Yo'q: {st['absent']} / {st['total']}\n\nYo'q:\n{lines or '—'}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="⏹ Dars tugadi", callback_data=f"end_lesson:{cid}")]]))


@router.callback_query(F.data.startswith("end_lesson:"))
async def end_lesson(cb: CallbackQuery):
    cid = int(cb.data.split(":")[1])
    s = await models.open_session(cid)
    if s:
        await models.end_session(s["id"])
    await cb.answer("⏹")
