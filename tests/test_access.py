from app.access import AccessDecision, decide_access


def test_admin_from_env_is_always_admin() -> None:
    assert decide_access(1332044796, 1332044796, False) == AccessDecision.ADMIN


def test_active_member_is_allowed() -> None:
    assert decide_access(42, 1332044796, True) == AccessDecision.ALLOWED


def test_stranger_is_ignored() -> None:
    assert decide_access(42, 1332044796, False) == AccessDecision.IGNORED
