from app.access import AccessDecision, decide_access

ADMIN_ID = 900001


def test_admin_from_env_is_always_admin() -> None:
    assert decide_access(ADMIN_ID, ADMIN_ID, False) == AccessDecision.ADMIN


def test_active_member_is_allowed() -> None:
    assert decide_access(42, ADMIN_ID, True) == AccessDecision.ALLOWED


def test_stranger_is_ignored() -> None:
    assert decide_access(42, ADMIN_ID, False) == AccessDecision.IGNORED
