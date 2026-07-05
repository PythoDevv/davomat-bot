from aiogram import Router, F
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext

import models
import broadcast
from bot.states import Broadcast

router = Router()


@router.callback_query(F.data.startswith("msg:"))
async def msg_start(cb: CallbackQuery, state: FSMContext):
    cid = int(cb.data.split(":")[1])
    c = await models.get_classroom(cid)
    if not c or c["owner_id"] != cb.from_user.id:
        return await cb.answer("⛔", show_alert=True)
    await state.set_state(Broadcast.text)
    await state.update_data(cid=cid)
    await cb.message.answer("Xabar matnini yuboring:")


@router.message(Broadcast.text)
async def msg_send(msg: Message, state: FSMContext):
    cid = (await state.get_data())["cid"]
    await state.clear()
    members = await models.classroom_members(cid)
    n = await broadcast.send_to([m["tg_id"] for m in members], f"📢 {msg.text}")
    await models.log_message(cid, msg.from_user.id, msg.text)
    await msg.answer(f"✅ {n} kishiga yuborildi")
