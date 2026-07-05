from fastapi import APIRouter, Header, HTTPException, Body

import models
from config import settings
from web.auth import parse_init_data

api = APIRouter(prefix="/api")


def _uid(init_data: str) -> int:
    try:
        return int(parse_init_data(init_data, settings.bot_token)["user"]["id"])
    except Exception:
        raise HTTPException(401, "bad initData")


@api.post("/auth")
async def auth(x_init_data: str = Header(...)):
    uid = _uid(x_init_data)
    u = await models.get_user(uid)
    return {"id": uid, "language": (u["language"] if u else settings.default_lang),
            "is_admin": uid in settings.superadmin_ids}


@api.get("/my/classrooms")
async def my_classrooms(x_init_data: str = Header(...)):
    uid = _uid(x_init_data)
    owned = await models.owned_classrooms(uid)
    joined = await models.joined_classrooms(uid)
    return {"owned": [dict(r) for r in owned], "joined": [dict(r) for r in joined]}


@api.post("/classrooms")
async def create(title: str = Body(..., embed=True), x_init_data: str = Header(...)):
    uid = _uid(x_init_data)
    c = await models.create_classroom(uid, title[:100])
    return dict(c)


@api.get("/classrooms/{cid}")
async def detail(cid: int, x_init_data: str = Header(...)):
    _uid(x_init_data)
    c = await models.get_classroom(cid)
    if not c:
        raise HTTPException(404)
    s = await models.open_session(cid)
    return {"classroom": dict(c), "open_session": dict(s) if s else None,
            "members": [dict(m) for m in await models.classroom_members(cid)]}


@api.post("/classrooms/{cid}/session/start")
async def sstart(cid: int, x_init_data: str = Header(...)):
    uid = _uid(x_init_data)
    c = await models.get_classroom(cid)
    if not c or c["owner_id"] != uid:
        raise HTTPException(403)
    return dict(await models.start_session(cid, uid))


@api.post("/classrooms/{cid}/session/end")
async def send(cid: int, x_init_data: str = Header(...)):
    uid = _uid(x_init_data)
    c = await models.get_classroom(cid)
    if not c or c["owner_id"] != uid:
        raise HTTPException(403)
    s = await models.open_session(cid)
    if s:
        await models.end_session(s["id"])
    return {"ok": True}


@api.post("/sessions/{sid}/confirm")
async def sconfirm(sid: int, x_init_data: str = Header(...)):
    uid = _uid(x_init_data)
    newly = await models.confirm(sid, uid)
    return {"ok": True, "newly": newly}


@api.get("/sessions/{sid}/stats")
async def sstats(sid: int, x_init_data: str = Header(...)):
    _uid(x_init_data)
    return await models.session_stats(sid)


@api.post("/classrooms/{cid}/message")
async def message(cid: int, text: str = Body(..., embed=True), x_init_data: str = Header(...)):
    uid = _uid(x_init_data)
    c = await models.get_classroom(cid)
    if not c or c["owner_id"] != uid:
        raise HTTPException(403)
    import broadcast
    members = await models.classroom_members(cid)
    n = await broadcast.send_to([m["tg_id"] for m in members], f"📢 {text}")
    await models.log_message(cid, uid, text)
    return {"sent": n}


@api.get("/admin/overview")
async def overview(x_init_data: str = Header(...)):
    uid = _uid(x_init_data)
    if uid not in settings.superadmin_ids:
        raise HTTPException(403)
    return await models.global_counts()


@api.get("/guide")
async def guide():
    return [dict(g) for g in await models.list_guide()]


@api.post("/user/language")
async def set_language(lang: str = Body(..., embed=True), x_init_data: str = Header(...)):
    if lang not in ("en", "ru", "uz"):
        raise HTTPException(400)
    try:
        data = parse_init_data(x_init_data, settings.bot_token)
    except Exception:
        raise HTTPException(401, "bad initData")
    u = data["user"]
    name = (u.get("first_name", "") + " " + u.get("last_name", "")).strip()
    await models.upsert_user(int(u["id"]), name, u.get("username"))  # ensure row exists
    await models.set_language(int(u["id"]), lang)
    return {"ok": True}
