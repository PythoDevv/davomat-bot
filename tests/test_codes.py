from models import gen_code


def test_code_length_and_charset():
    c = gen_code(8)
    assert len(c) == 8
    assert all(ch.isalnum() for ch in c)


def test_codes_differ():
    assert gen_code() != gen_code()   # 62^8 space, collision ~never
