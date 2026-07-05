from pathlib import Path

from babel.support import Translations
from babel.messages.pofile import read_po
from babel.messages.mofile import write_mo

LANGS = ("en", "ru", "uz")
_BASE = Path(__file__).parent / "locales"
_cache: dict[str, Translations] = {}


def compile_all():
    """Compile every locale's .po -> .mo so gettext can load them."""
    for lang in LANGS:
        d = _BASE / lang / "LC_MESSAGES"
        po, mo = d / "davomat.po", d / "davomat.mo"
        if po.exists():
            with po.open("rb") as f:
                catalog = read_po(f)
            with mo.open("wb") as f:
                write_mo(f, catalog)


def t(lang: str, key: str) -> str:
    if lang not in LANGS:
        lang = "uz"
    if lang not in _cache:
        _cache[lang] = Translations.load(_BASE, [lang], domain="davomat")
    return _cache[lang].gettext(key)


def catalog_dict(lang: str) -> dict[str, str]:
    if lang not in LANGS:
        lang = "uz"
    with (_BASE / lang / "LC_MESSAGES" / "davomat.po").open("rb") as f:
        catalog = read_po(f)
    return {m.id: (m.string or m.id) for m in catalog if m.id}
