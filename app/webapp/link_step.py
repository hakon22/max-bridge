"""Шаги входа MAX в Mini App. Значения уходят в JSON /api/auth/max."""

from enum import StrEnum


class LinkAuthStep(StrEnum):
    """Шаг опроса и формы входа."""

    IDLE = "IDLE"
    CODE = "CODE"
    PASSWORD = "PASSWORD"
