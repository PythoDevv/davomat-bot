from fastapi import HTTPException

import i18n
from web.api import api


@api.get("/i18n/{lang}")
async def i18n_catalog(lang: str):
    if lang not in i18n.LANGS:
        raise HTTPException(404)
    return i18n.catalog_dict(lang)
