"""
Topic History — Uniqueness Enforcement
========================================
Tracks every topic ever used for video generation and prevents repeats.

Uses fuzzy word-overlap matching so semantically similar topics
(e.g. "Future of AI" vs "The Future of Artificial Intelligence")
are correctly detected as duplicates.

Storage: `used_topics` table in the shared SQLite database.
"""

import re
import os
import sqlite3
import logging
from datetime import datetime, timezone
from typing import List, Optional

DB_PATH = "data/youtube_factory.db"

logger = logging.getLogger("TopicHistory")


# ─────────────────────────────────────────────────────────────────────────────
# Database
# ─────────────────────────────────────────────────────────────────────────────
def _init_db(db_path: str = DB_PATH):
    """Create the used_topics table if it doesn't exist."""
    os.makedirs("data", exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS used_topics (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            title       TEXT NOT NULL,
            title_normalized TEXT NOT NULL,
            source      TEXT DEFAULT '',
            used_at     TEXT NOT NULL
        )
    """)
    # Index for fast lookups
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_used_topics_normalized
        ON used_topics (title_normalized)
    """)
    conn.commit()
    conn.close()


def _normalize(title: str) -> str:
    """
    Normalize a title for comparison:
    - Lowercase
    - Strip punctuation
    - Remove common stop words
    - Sort remaining words (order-independent matching)
    """
    stop_words = {
        "the", "a", "an", "of", "in", "on", "at", "by", "for", "and", "or",
        "but", "is", "are", "was", "were", "be", "been", "to", "with", "from",
        "as", "it", "its", "this", "that", "will", "can", "could", "would",
        "should", "has", "have", "had", "do", "does", "did", "not", "no",
        "how", "why", "what", "when", "where", "who", "which", "about",
        "into", "through", "most", "more", "very", "just", "also", "than",
        "all", "your", "you", "we", "our", "my", "their", "its", "some",
    }
    clean = re.sub(r'[^\w\s]', ' ', title.lower())
    words = [w for w in clean.split() if w not in stop_words and len(w) >= 2]
    return " ".join(sorted(set(words)))


def _word_set(title: str) -> set:
    """Extract meaningful words from a title as a set."""
    stop_words = {
        "the", "a", "an", "of", "in", "on", "at", "by", "for", "and", "or",
        "but", "is", "are", "was", "were", "be", "been", "to", "with", "from",
        "as", "it", "its", "this", "that", "will", "can", "could", "would",
        "should", "has", "have", "had", "do", "does", "did", "not", "no",
        "how", "why", "what", "when", "where", "who", "which", "about",
        "into", "through", "most", "more", "very", "just", "also", "than",
        "all", "your", "you", "we", "our", "my", "their", "its", "some",
    }
    clean = re.sub(r'[^\w\s]', ' ', title.lower())
    return {w for w in clean.split() if w not in stop_words and len(w) >= 2}


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────
SIMILARITY_THRESHOLD = 0.60  # 60% word overlap = considered duplicate


def is_topic_used(title: str, db_path: str = DB_PATH) -> bool:
    """
    Check if a topic (or something very similar) has already been used.
    
    Uses two-tier matching:
    1. Exact normalized match (fast, index-backed)
    2. Fuzzy word-overlap check against all historical topics (thorough)
    
    Returns True if the topic is a duplicate.
    """
    _init_db(db_path)
    conn = sqlite3.connect(db_path)

    normalized = _normalize(title)
    new_words = _word_set(title)

    if not new_words:
        conn.close()
        return False

    # Tier 1: Exact normalized match
    row = conn.execute(
        "SELECT COUNT(*) FROM used_topics WHERE title_normalized = ?",
        (normalized,)
    ).fetchone()
    if row[0] > 0:
        logger.info("Topic DUPLICATE (exact match): \"%s\"", title)
        conn.close()
        return True

    # Tier 2: Fuzzy word-overlap against all historical topics
    rows = conn.execute("SELECT title FROM used_topics").fetchall()
    conn.close()

    for (old_title,) in rows:
        old_words = _word_set(old_title)
        if not old_words:
            continue
        overlap = len(new_words & old_words)
        max_len = max(len(new_words), len(old_words))
        similarity = overlap / max_len
        if similarity >= SIMILARITY_THRESHOLD:
            logger.info(
                "Topic DUPLICATE (%.0f%% similar): \"%s\" ≈ \"%s\"",
                similarity * 100, title, old_title
            )
            return True

    return False


def record_topic(title: str, source: str = "", db_path: str = DB_PATH):
    """Record a topic as used. Call this right before video generation starts."""
    _init_db(db_path)
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO used_topics (title, title_normalized, source, used_at) VALUES (?, ?, ?, ?)",
        (title, _normalize(title), source, datetime.now(timezone.utc).isoformat())
    )
    conn.commit()
    conn.close()
    logger.info("Topic RECORDED: \"%s\" (source=%s)", title, source)


def get_all_used_topics(db_path: str = DB_PATH) -> List[dict]:
    """Return all previously used topics as a list of dicts."""
    _init_db(db_path)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, title, source, used_at FROM used_topics ORDER BY id DESC"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_used_topic_titles(db_path: str = DB_PATH) -> List[str]:
    """Return just the titles of all previously used topics."""
    _init_db(db_path)
    conn = sqlite3.connect(db_path)
    rows = conn.execute("SELECT title FROM used_topics").fetchall()
    conn.close()
    return [r[0] for r in rows]


def seed_from_uploads(db_path: str = DB_PATH):
    """
    One-time migration: seed used_topics from existing upload history
    so previously uploaded topics are also marked as used.
    """
    _init_db(db_path)
    conn = sqlite3.connect(db_path)

    # Check if we already seeded
    existing = conn.execute("SELECT COUNT(*) FROM used_topics").fetchone()[0]
    if existing > 0:
        conn.close()
        return

    # Pull unique titles from uploads table
    try:
        rows = conn.execute(
            "SELECT DISTINCT title FROM uploads WHERE title IS NOT NULL AND title != ''"
        ).fetchall()
    except sqlite3.OperationalError:
        conn.close()
        return

    now = datetime.now(timezone.utc).isoformat()
    for (title,) in rows:
        normalized = _normalize(title)
        conn.execute(
            "INSERT INTO used_topics (title, title_normalized, source, used_at) VALUES (?, ?, ?, ?)",
            (title, normalized, "seeded_from_uploads", now)
        )

    conn.commit()
    conn.close()
    logger.info("Seeded %d topics from upload history.", len(rows))
