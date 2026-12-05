"""Белый список по @username и отложенные приглашения."""

from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest

from app.models import PendingInvite, TelegramUser, UserRole
from app.telegram_username import (
    WhitelistTargetKind,
    is_valid_telegram_username,
    normalize_telegram_username,
    parse_whitelist_target,
    storage_username,
)
from app.whitelist_invites import claim_pending_invite


def test_parse_whitelist_target_accepts_numeric_id() -> None:
    target = parse_whitelist_target("123456789")
    assert target.kind == WhitelistTargetKind.TELEGRAM_ID
    assert target.telegram_id == 123456789


def test_parse_whitelist_target_accepts_username_with_at() -> None:
    target = parse_whitelist_target("@HakonXak")
    assert target.kind == WhitelistTargetKind.USERNAME
    assert target.username_lower == "hakonxak"


def test_parse_whitelist_target_accepts_username_without_at() -> None:
    target = parse_whitelist_target("valid_user")
    assert target.kind == WhitelistTargetKind.USERNAME
    assert target.username_lower == "valid_user"


def test_parse_whitelist_target_rejects_short_username() -> None:
    target = parse_whitelist_target("@abcd")
    assert target.kind == WhitelistTargetKind.INVALID


def test_parse_whitelist_target_rejects_bad_characters() -> None:
    target = parse_whitelist_target("@user-name")
    assert target.kind == WhitelistTargetKind.INVALID


def test_normalize_username_is_case_insensitive() -> None:
    assert normalize_telegram_username("@SoMe_Name") == "some_name"


def test_is_valid_telegram_username_bounds() -> None:
    assert is_valid_telegram_username("a" * 5)
    assert is_valid_telegram_username("a" * 32)
    assert not is_valid_telegram_username("a" * 4)
    assert not is_valid_telegram_username("a" * 33)


def test_storage_username_lowercases() -> None:
    assert storage_username("MixedCase") == ("mixedcase", "mixedcase")
    assert storage_username(None) == (None, None)


@dataclass
class _FakePending:
    username_lower: str
    invited_by_telegram_id: int
    id: int = 1
    created: datetime = field(default_factory=lambda: datetime.now(UTC))


class _InviteRepository:
    def __init__(self) -> None:
        self.pending: dict[str, _FakePending] = {}
        self.allowed: set[int] = set()

    async def take_pending_invite(self, username_lower: str) -> PendingInvite | None:
        invite = self.pending.pop(username_lower, None)
        if invite is None:
            return None
        return PendingInvite(
            id=invite.id,
            username_lower=invite.username_lower,
            invited_by_telegram_id=invite.invited_by_telegram_id,
            created=invite.created,
        )

    async def allow_user(self, telegram_id: int) -> TelegramUser:
        self.allowed.add(telegram_id)
        return TelegramUser(id=1, telegram_id=telegram_id, role=UserRole.USER)


class _LookupRepository(_InviteRepository):
    def __init__(self, active_user: TelegramUser | None) -> None:
        super().__init__()
        self._active_user = active_user

    async def get_active_user_by_username_lower(self, username_lower: str) -> TelegramUser | None:
        if self._active_user and self._active_user.username_lower == username_lower:
            return self._active_user
        return None


@pytest.mark.asyncio
async def test_claim_pending_invite_grants_access_on_start() -> None:
    repository = _InviteRepository()
    repository.pending["hakonxak"] = _FakePending(
        username_lower="hakonxak",
        invited_by_telegram_id=999,
    )
    claim = await claim_pending_invite(
        repository,  # type: ignore[arg-type]
        telegram_id=42,
        username="HakonXak",
    )
    assert claim is not None
    assert claim.invite.username_lower == "hakonxak"
    assert 42 in repository.allowed
    assert "hakonxak" not in repository.pending


@pytest.mark.asyncio
async def test_known_username_active_user_lookup() -> None:
    active = TelegramUser(
        id=3,
        telegram_id=555,
        username="hakonxak",
        username_lower="hakonxak",
        role=UserRole.USER,
    )
    repository = _LookupRepository(active)
    found = await repository.get_active_user_by_username_lower("HakonXak".lower())
    assert found is not None
    assert found.telegram_id == 555


@pytest.mark.asyncio
async def test_claim_pending_invite_without_username() -> None:
    repository = _InviteRepository()
    claim = await claim_pending_invite(
        repository,  # type: ignore[arg-type]
        telegram_id=42,
        username=None,
    )
    assert claim is None
