from app.titles import is_max_service_chat, resolve_chat_title, topic_title


def test_topic_title_is_one_line_and_short() -> None:
    assert topic_title("  Мама\nи папа  ") == "Мама и папа"
    assert topic_title("") == "Чат"
    assert len(topic_title("я" * 200)) == 128


def test_dialog_without_title_uses_the_person_name() -> None:
    assert resolve_chat_title(None, "Аня", 15) == "Аня"
    assert resolve_chat_title("  ", None, 15) == "Чат 15"
    assert resolve_chat_title("Семья", "Аня", 15) == "Семья"


def test_service_chat_without_a_name_is_called_max() -> None:
    assert is_max_service_chat(0, "DIALOG", None) is False
    assert resolve_chat_title(None, None, 0, service=True) == "Избранное"
    assert resolve_chat_title("Поддержка", None, 0, service=True) == "Избранное"
    assert is_max_service_chat(15, "DIALOG", {"OFFICIAL": True}) is True
    assert is_max_service_chat(15, "DIALOG", None, ["BOT", "OFFICIAL"]) is True
    assert is_max_service_chat(15, "DIALOG", None, other_participants=0) is True
    assert is_max_service_chat(15, "CHAT", None, ["OFFICIAL"]) is False
    assert is_max_service_chat(15, "DIALOG", None, ["ONEME", "TT"], other_participants=1) is False
    assert resolve_chat_title(None, None, 15, service=False) == "Чат 15"
    assert resolve_chat_title("Поддержка", None, 15, service=True) == "Поддержка"
    assert (
        is_max_service_chat(
            619538753,
            "DIALOG",
            None,
            other_participants=1,
            peer_name="Безопасность",
        )
        is True
    )
    assert resolve_chat_title(None, "Безопасность", 619538753) == "MAX"
    assert resolve_chat_title("Безопасность", "Аня", 15) == "MAX"
    assert resolve_chat_title(None, "Max", 15) == "Max"
