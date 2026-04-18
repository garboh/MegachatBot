import mysql.connector
from mysql.connector import pooling
import logging
from config import DB_CONFIG, LEVEL_THRESHOLDS, TITLES

try:
    db_pool = mysql.connector.pooling.MySQLConnectionPool(**DB_CONFIG)
except Exception as e:
    print(f"DB Error: {e}")
    exit(1)

def execute_query(query, params=(), fetch=False, commit=False, return_rowcount=False):
    conn = None
    cursor = None
    try:
        conn = db_pool.get_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute(query, params)
        if commit:
            conn.commit()
        if fetch:
            return cursor.fetchall()
        if return_rowcount:
            return cursor.rowcount
        return cursor.lastrowid
    except Exception as e:
        logging.error(f"SQL Error: {e}")
        return None
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()

def get_user(user_id):
    res = execute_query("SELECT * FROM users WHERE user_id = %s", (user_id,), fetch=True)
    return res[0] if res else None

def add_xp(user_id, amount):
    user = get_user(user_id)
    if not user:
        return False, 0, ""

    new_xp = user['xp'] + amount
    current_lvl = user['level']

    new_lvl = 1
    for lvl, threshold in sorted(LEVEL_THRESHOLDS.items()):
        if new_xp >= threshold:
            new_lvl = lvl

    title = TITLES.get(new_lvl, user['title'])
    execute_query(
        "UPDATE users SET xp=%s, level=%s, title=%s WHERE user_id=%s",
        (new_xp, new_lvl, title, user_id), commit=True
    )
    return (new_lvl > current_lvl), new_lvl, title

def upgrade_tier(user_id, new_tier, end_date=None):
    if end_date:
        execute_query(
            "UPDATE users SET tier=%s, subscription_end=%s WHERE user_id=%s",
            (new_tier, end_date, user_id), commit=True
        )
    else:
        execute_query("UPDATE users SET tier=%s WHERE user_id=%s", (new_tier, user_id), commit=True)

def downgrade_expired_users():
    execute_query(
        "UPDATE users SET tier='free', subscription_end=NULL WHERE subscription_end < CURDATE() AND tier != 'free'",
        commit=True
    )

def add_report(reporter_id: int, reported_id: int, reason: str):
    execute_query(
        "INSERT INTO reports (reporter_id, reported_id, reason) VALUES (%s, %s, %s)",
        (reporter_id, reported_id, reason), commit=True
    )
    execute_query(
        "UPDATE users SET report_count = report_count + 1 WHERE user_id = %s",
        (reported_id,), commit=True
    )

def get_leaderboard(limit: int = 5):
    return execute_query(
        "SELECT user_id, username, level, title, xp FROM users ORDER BY xp DESC LIMIT %s",
        (limit,), fetch=True
    )
