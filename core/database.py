"""SQLite: пользователи, выбранное общежитие и журнал действий для статистики."""

import sqlite3

from core.config import DB_PATH


def get_connection(path=None) -> sqlite3.Connection:
    path = path or DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    _create_tables(conn)
    return conn


def _create_tables(conn: sqlite3.Connection):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            chat_id     INTEGER PRIMARY KEY,
            username    TEXT,
            first_name  TEXT,
            dorm        TEXT,
            first_seen  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_seen   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS activity_log (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id     INTEGER NOT NULL,
            action      TEXT NOT NULL,
            detail      TEXT,
            timestamp   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_activity_log_ts ON activity_log(timestamp);
        CREATE INDEX IF NOT EXISTS idx_activity_log_action ON activity_log(action);

        -- какие сообщения у админа — пересланные отзывы и от кого: по реплаю на них
        -- бот находит автора и отправляет ему ответ
        CREATE TABLE IF NOT EXISTS feedback (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id           INTEGER NOT NULL,
            admin_chat_id     INTEGER NOT NULL,
            admin_message_id  INTEGER NOT NULL,
            timestamp         TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_feedback_admin_msg ON feedback(admin_chat_id, admin_message_id);
    """)


def track_user(conn, chat_id: int, username: str = None, first_name: str = None):
    conn.execute("""
        INSERT INTO users (chat_id, username, first_name) VALUES (?, ?, ?)
        ON CONFLICT(chat_id) DO UPDATE SET
            username = excluded.username,
            first_name = excluded.first_name,
            last_seen = CURRENT_TIMESTAMP
    """, (chat_id, username, first_name))
    conn.commit()


def get_dorm(conn, chat_id: int) -> str | None:
    row = conn.execute("SELECT dorm FROM users WHERE chat_id = ?", (chat_id,)).fetchone()
    return row['dorm'] if row else None


def set_dorm(conn, chat_id: int, dorm: str):
    conn.execute("""
        INSERT INTO users (chat_id, dorm) VALUES (?, ?)
        ON CONFLICT(chat_id) DO UPDATE SET dorm = excluded.dorm
    """, (chat_id, dorm))
    conn.commit()


def log_action(conn, chat_id: int, action: str, detail: str = None):
    conn.execute(
        "INSERT INTO activity_log (chat_id, action, detail) VALUES (?, ?, ?)",
        (chat_id, action, detail),
    )
    conn.commit()


def last_context(conn, chat_id: int) -> tuple[str, str] | None:
    """Что человек делал последним: ('open', id раздела) или ('search_miss', запрос)."""
    row = conn.execute("""
        SELECT action, detail FROM activity_log
        WHERE chat_id = ? AND action IN ('open', 'search', 'search_miss')
        ORDER BY id DESC LIMIT 1
    """, (chat_id,)).fetchone()
    return (row['action'], row['detail']) if row else None


def add_feedback(conn, chat_id: int, admin_chat_id: int, admin_message_ids: list[int]):
    conn.executemany(
        "INSERT INTO feedback (chat_id, admin_chat_id, admin_message_id) VALUES (?, ?, ?)",
        [(chat_id, admin_chat_id, m) for m in admin_message_ids],
    )
    conn.commit()


def feedback_author(conn, admin_chat_id: int, admin_message_id: int) -> int | None:
    row = conn.execute(
        "SELECT chat_id FROM feedback WHERE admin_chat_id = ? AND admin_message_id = ?",
        (admin_chat_id, admin_message_id),
    ).fetchone()
    return row['chat_id'] if row else None


def get_stats(conn, exclude: set[int] = frozenset()) -> dict:
    """Статистика без учёта админов — они ходят по боту чаще всех."""
    ex = tuple(exclude)
    not_admin = f"chat_id NOT IN ({','.join('?' * len(ex))})" if ex else "1=1"

    def one(sql, *params):
        return conn.execute(sql, params + ex).fetchone()[0]

    def rows(sql, *params):
        return conn.execute(sql, params + ex).fetchall()

    return {
        'users': one(f"SELECT COUNT(*) FROM users WHERE {not_admin}"),
        'active_today': one(f"SELECT COUNT(DISTINCT chat_id) FROM activity_log "
                            f"WHERE timestamp > date('now') AND {not_admin}"),
        'active_week': one(f"SELECT COUNT(DISTINCT chat_id) FROM activity_log "
                           f"WHERE timestamp > date('now', '-7 days') AND {not_admin}"),
        'by_dorm': rows(f"SELECT COALESCE(dorm, '—') AS dorm, COUNT(*) AS c FROM users "
                        f"WHERE {not_admin} GROUP BY dorm ORDER BY c DESC"),
        'top_nodes': rows(f"SELECT detail, COUNT(*) AS c FROM activity_log "
                          f"WHERE action = 'open' AND timestamp > date('now', '-7 days') "
                          f"AND {not_admin} GROUP BY detail ORDER BY c DESC LIMIT 10"),
        'feedback_month': one(f"SELECT COUNT(*) FROM activity_log "
                              f"WHERE action = 'feedback' AND timestamp > date('now', '-30 days') "
                              f"AND {not_admin}"),
        'missed_searches': rows(f"SELECT detail, COUNT(*) AS c FROM activity_log "
                                f"WHERE action = 'search_miss' AND timestamp > date('now', '-30 days') "
                                f"AND {not_admin} GROUP BY detail ORDER BY c DESC LIMIT 10"),
    }
