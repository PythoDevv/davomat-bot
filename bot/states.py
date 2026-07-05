from aiogram.fsm.state import State, StatesGroup


class CreateClassroom(StatesGroup):
    title = State()


class Broadcast(StatesGroup):
    text = State()


class GuideForm(StatesGroup):
    title = State()
    content = State()
