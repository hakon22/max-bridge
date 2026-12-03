from app.titles import resolve_chat_title, topic_title


def test_topic_title_is_one_line_and_short() -> None:
    assert topic_title("  Мама\nи папа  ") == "Мама и папа"
    assert topic_title("") == "Чат"
    assert len(topic_title("я" * 200)) == 128


def test_dialog_without_title_uses_the_person_name() -> None:
    assert resolve_chat_title(None, "Аня", 15) == "Аня"
    assert resolve_chat_title("  ", None, 15) == "Чат 15"
    assert resolve_chat_title("Семья", "Аня", 15) == "Семья"
