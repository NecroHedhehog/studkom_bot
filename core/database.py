"""SQLite: пользователи, выбранное общежитие и журнал действий для статистики."""

import sqlite3

from core.config import DB_PATH


def get_connection() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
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
        'missed_searches': rows(f"SELECT detail, COUNT(*) AS c FROM activity_log "
                                f"WHERE action = 'search_miss' AND timestamp > date('now', '-30 days') "
                                f"AND {not_admin} GROUP BY detail ORDER BY c DESC LIMIT 10"),
    }
