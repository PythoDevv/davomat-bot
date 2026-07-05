from aiogram import Router, F
from aiogram.types import CallbackQuery, Message, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext

import models
from bot.dispatcher import is_admin
from bot.states import GuideForm

router = Router()


def admin_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Qo'llanma qo'shish", callback_data="admin_guide_add")],
        [InlineKeyboardButton(text="📊 Statistika", callback_data="admin_counts")],
    ])


@router.callback_query(F.data == "admin")
async def admin(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        return await cb.answer("⛔", show_alert=True)
    await cb.message.answer("🛠", reply_markup=admin_kb())


@router.callback_query(F.data == "admin_counts")
async def admin_counts(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        return await cb.answer("⛔", show_alert=True)
    c = await models.global_counts()
    await cb.message.answer(f"👤 {c['users']}\n📘 {c['classrooms']}\n▶️ {c['sessions']}")


@router.callback_query(F.data == "admin_guide_add")
async def guide_add_start(cb: CallbackQuery, state: FSMContext):
    if not is_admin(cb.from_user.id):
        return await cb.answer("⛔", show_alert=True)
    await state.set_state(GuideForm.title)
    await cb.message.answer("Sarlavha:")


@router.message(GuideForm.title)
async def guide_add_title(msg: Message, state: FSMContext):
    await state.update_data(title=msg.text.strip())
    await state.set_state(GuideForm.content)
    await msg.answer("Matn:")


@router.message(GuideForm.content)
async def guide_add_content(msg: Message, state: FSMContext):
    data = await state.get_data()
    await state.clear()
    await models.add_guide(data["title"], msg.text.strip())
    await msg.answer("✅ Qo'shildi")
