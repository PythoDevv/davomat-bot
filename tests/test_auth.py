import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

import pytest

from web.auth import parse_init_data

BOT_TOKEN = "123:ABC"


def _signed(user: dict, auth_date: int | None = None) -> str:
    auth_date = auth_date or int(time.time())
    fields = {"user": json.dumps(user), "auth_date": str(auth_date)}
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    h = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode({**fields, "hash": h})


def test_valid_init_data_parses():
    data = parse_init_data(_signed({"id": 42, "first_name": "A"}), BOT_TOKEN)
    assert data["user"]["id"] == 42


def test_tampered_hash_rejected():
    raw = _signed({"id": 42}) + "&x=1"  # extra field breaks the hash
    with pytest.raises(ValueError):
        parse_init_data(raw, BOT_TOKEN)


def test_expired_rejected():
    old = int(time.time()) - 90000
    with pytest.raises(ValueError):
        parse_init_data(_signed({"id": 42}, auth_date=old), BOT_TOKEN)
