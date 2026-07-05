from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo

from config import settings
from i18n import t


def main_menu(lang: str, is_admin: bool) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=t(lang, "menu.my_classrooms"), callback_data="my_classrooms")],
        [InlineKeyboardButton(text=t(lang, "menu.create_classroom"), callback_data="create_classroom")],
        [InlineKeyboardButton(text=t(lang, "menu.guide"), callback_data="guide")],
        [InlineKeyboardButton(text=t(lang, "menu.language"), callback_data="language")],
    ]
    if settings.webapp_url:
        rows.append([InlineKeyboardButton(
            text=t(lang, "menu.open_webapp"), web_app=WebAppInfo(url=settings.webapp_url))])
    if is_admin:
        rows.append([InlineKeyboardButton(text=t(lang, "menu.admin"), callback_data="admin")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def language_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="O'zbekcha", callback_data="setlang:uz"),
        InlineKeyboardButton(text="Русский", callback_data="setlang:ru"),
        InlineKeyboardButton(text="English", callback_data="setlang:en"),
    ]])
