from config import _ids


def test_ids_parses_and_dedupes():
    assert _ids("111, 222,222") == {111, 222}


def test_ids_empty():
    assert _ids("") == set()
