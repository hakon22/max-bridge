from app.phone import is_sms_code, mask_phone, normalize_phone


def test_russian_numbers_become_plus_seven() -> None:
    assert normalize_phone("+7 999 123-45-67") == "+79991234567"
    assert normalize_phone("89991234567") == "+79991234567"
    assert normalize_phone("9991234567") == "+79991234567"
    assert normalize_phone("7 (999) 123-45-67") == "+79991234567"


def test_explicit_international_number_keeps_country() -> None:
    assert normalize_phone("+1 202 555 0123") == "+12025550123"


def test_garbage_is_not_a_phone() -> None:
    assert normalize_phone("привет") is None
    assert normalize_phone("123") is None
    assert normalize_phone("") is None


def test_sms_code_is_digits_only() -> None:
    assert is_sms_code("1234")
    assert is_sms_code("12345678")
    assert not is_sms_code("123")
    assert not is_sms_code("12 34")
    assert not is_sms_code("code")


def test_phone_mask_hides_the_middle() -> None:
    assert mask_phone("+79991234567") == "+799***67"
