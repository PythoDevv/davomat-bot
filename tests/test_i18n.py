import i18n


def test_compile_and_translate():
    i18n.compile_all()
    assert i18n.t("uz", "attendance.confirm") == "✅ Tasdiqlash"
    assert i18n.t("en", "menu.guide") != "menu.guide"   # translated, not the key


def test_unknown_lang_falls_back_to_uz():
    assert i18n.t("fr", "attendance.confirm") == "✅ Tasdiqlash"


def test_catalog_dict_has_keys():
    d = i18n.catalog_dict("uz")
    assert d["attendance.start"] == "▶️ Dars boshlandi"
