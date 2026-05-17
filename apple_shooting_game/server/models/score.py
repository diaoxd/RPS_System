"""分数数据模型"""
import sqlite3
from datetime import datetime
from contextlib import contextmanager
from ..config import DATABASE


def init_db():
    """初始化数据库表"""
    with get_conn() as conn:
        conn.execute('''
            CREATE TABLE IF NOT EXISTS scores (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                player_name TEXT NOT NULL,
                target_name TEXT NOT NULL,
                result TEXT NOT NULL,
                shots INTEGER DEFAULT 0,
                distance INTEGER DEFAULT 500,
                angle REAL DEFAULT 45,
                power REAL DEFAULT 550,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')


@contextmanager
def get_conn():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def save_score(player_name, target_name, result, shots, distance, angle, power):
    """保存一局分数"""
    with get_conn() as conn:
        conn.execute(
            'INSERT INTO scores (player_name, target_name, result, shots, distance, angle, power) '
            'VALUES (?, ?, ?, ?, ?, ?, ?)',
            (player_name, target_name, result, shots, distance, angle, power)
        )


def get_top_scores(limit=10):
    """获取排行榜"""
    with get_conn() as conn:
        rows = conn.execute(
            'SELECT * FROM scores ORDER BY created_at DESC LIMIT ?',
            (limit,)
        ).fetchall()
        return [dict(r) for r in rows]


def get_stats():
    """获取统计概览"""
    with get_conn() as conn:
        total = conn.execute('SELECT COUNT(*) as c FROM scores').fetchone()['c']
        hits = conn.execute(
            "SELECT COUNT(*) as c FROM scores WHERE result='hit_apple'"
        ).fetchone()['c']
        return {
            'total_games': total,
            'apple_hits': hits,
            'hit_rate': round(hits / total * 100, 1) if total > 0 else 0
        }
