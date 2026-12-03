"""Обратная связь в базе: кто последним что открыл, связь «сообщение у админа → автор»."""

import pytest

from core.database import (
    add_feedback, feedback_author, get_connection, get_stats, last_context, log_action,
)


@pytest.fixture
def conn(tmp_path):
    c = get_connection(tmp_path / 'bot.db')
    yield c
    c.close()


def test_last_context_takes_latest_open_or_search(conn):
    assert last_context(conn, 1) is None
    log_action(conn, 1, 'open', 'kassa_dsv')
    log_action(conn, 1, 'help')
    assert last_context(conn, 1) == ('open', 'kassa_dsv')
    log_action(conn, 1, 'search_miss', 'робокопи')
    log_action(conn, 1, 'feedback_start')
    assert last_context(conn, 1) == ('search_miss', 'робокопи')
    assert last_context(conn, 2) is None


def test_reply_finds_author_by_any_forwarded_message(conn):
    add_feedback(conn, chat_id=111, admin_chat_id=900, admin_message_ids=[50, 51])
    assert feedback_author(conn, 900, 50) == 111
    assert feedback_author(conn, 900, 51) == 111
    assert feedback_author(conn, 900, 52) is None
    # тот же номер сообщения в другом чате — не наш отзыв
    assert feedback_author(conn, 901, 50) is None


def test_stats_count_feedback_without_admins(conn):
    log_action(conn, 1, 'feedback', 'ошибка в кассе')
    log_action(conn, 2, 'feedback', 'нет раздела')
    assert get_stats(conn)['feedback_month'] == 2
    assert get_stats(conn, exclude={2})['feedback_month'] == 1
