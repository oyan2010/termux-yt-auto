import sqlite3
import json
from pathlib import Path
from datetime import date

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / 'db.sqlite3'

def init_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS processed_videos (
            url TEXT PRIMARY KEY,
            video_id TEXT,
            title TEXT,
            date_processed TEXT
        )
    ''')
    conn.commit()
    conn.close()

def get_processed_urls():
    init_db()
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('SELECT url FROM processed_videos')
    urls = {row[0] for row in cursor.fetchall()}
    conn.close()
    return urls

def add_processed_video(video_data):
    init_db()
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        INSERT OR REPLACE INTO processed_videos (url, video_id, title, date_processed)
        VALUES (?, ?, ?, ?)
    ''', (
        video_data.get('URL', ''),
        video_data.get('id', ''),
        video_data.get('Title', ''),
        date.today().isoformat()
    ))
    conn.commit()
    conn.close()

def has_processed_today():
    init_db()
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    today_str = date.today().isoformat()
    cursor.execute('SELECT COUNT(*) FROM processed_videos WHERE date_processed = ?', (today_str,))
    count = cursor.fetchone()[0]
    conn.close()
    return count > 0
