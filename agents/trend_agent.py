"""
Trend Discovery Agent — Production Ready
=========================================
Fetches trending topics from 3 confirmed-working free sources:
  1. Reddit RSS feeds    (no API key, 25 posts per subreddit)
  2. HackerNews API      (no API key, official Firebase API)
  3. Google News RSS     (no API key, topic-scoped feeds)

Scoring:
  - Each source normalizes raw engagement to 0-100
  - Source weights: Reddit=1.5, HackerNews=1.3, Google News=1.0
  - Topics deduped by title similarity before storing

Storage:
  - All topics persisted to SQLite `trend_topics` table
  - Top unselected topic auto-selected and marked in DB
"""

import sqlite3
import json
import time
import re
import logging
import os
import sys
import feedparser
import requests
from datetime import datetime, timezone
from dataclasses import dataclass
from typing import Optional, List

# Ensure project root is on path for core imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.topic_history import is_topic_used, record_topic, seed_from_uploads

# ─────────────────────────────────────────────────────────────────────────────
# Logging
# ─────────────────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - [TrendAgent] - %(levelname)s - %(message)s"
)
logger = logging.getLogger("TrendAgent")

DB_PATH = "data/youtube_factory.db"


# ─────────────────────────────────────────────────────────────────────────────
# Data Model
# ─────────────────────────────────────────────────────────────────────────────
@dataclass
class TrendTopic:
    title: str
    source: str        # 'reddit' | 'hackernews' | 'google_news'
    score: float       # Normalized 0–150 (after weight)
    raw_score: float   # Raw engagement number
    url: str
    fetched_at: str


# ─────────────────────────────────────────────────────────────────────────────
# Database
# ─────────────────────────────────────────────────────────────────────────────
def init_db(db_path: str = DB_PATH):
    import os
    os.makedirs("data", exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS trend_topics (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            title       TEXT NOT NULL,
            source      TEXT NOT NULL,
            score       REAL NOT NULL,
            raw_score   REAL NOT NULL,
            url         TEXT,
            fetched_at  TEXT NOT NULL,
            selected    INTEGER DEFAULT 0
        )
    """)
    conn.commit()
    conn.close()
    logger.info("Database ready at %s", db_path)


def save_topics(topics: list, db_path: str = DB_PATH):
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    for t in topics:
        cur.execute("""
            INSERT INTO trend_topics (title, source, score, raw_score, url, fetched_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (t.title, t.source, t.score, t.raw_score, t.url, t.fetched_at))
    conn.commit()
    conn.close()
    logger.info("Saved %d topics to database.", len(topics))


def mark_selected(topic_id: int, db_path: str = DB_PATH):
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE trend_topics SET selected = 1 WHERE id = ?", (topic_id,))
    conn.commit()
    conn.close()


def get_todays_top_topic(db_path: str = DB_PATH) -> Optional[dict]:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("""
        SELECT * FROM trend_topics
        WHERE fetched_at LIKE ? AND selected = 0
        ORDER BY score DESC LIMIT 1
    """, (f"{today}%",))
    row = cur.fetchone()
    conn.close()
    return dict(row) if row else None


# ─────────────────────────────────────────────────────────────────────────────
# Fetchers
# ─────────────────────────────────────────────────────────────────────────────

def fetch_reddit(subreddits: list = None, limit_per_sub: int = 10) -> list:
    """
    Fetch hot posts via Reddit's public RSS feed (no auth required).
    Uses feedparser — bypasses the 403 JSON API block.
    """
    if subreddits is None:
        subreddits = [
            # Tech & AI (core)
            "technology", "artificial", "ChatGPT", "singularity",
            "MachineLearning", "futurology",
            # Viral niches (high engagement, broad appeal)
            "Damnthatsinteresting", "todayilearned", "interestingasfuck",
            "mildlyinfuriating", "explainlikeimfive",
            # Money & motivation
            "personalfinance", "Entrepreneur",
            # Science & space
            "space", "science",
        ]

    logger.info("Fetching Reddit RSS from %d subreddits...", len(subreddits))
    topics = []
    now = datetime.now(timezone.utc).isoformat()

    for sub in subreddits:
        try:
            url = f"https://www.reddit.com/r/{sub}/hot.rss"
            feed = feedparser.parse(url)
            for entry in feed.entries[:limit_per_sub]:
                title = entry.get("title", "").strip()
                if not title or len(title) < 10:
                    continue
                # Reddit RSS doesn't include score, so we weight by rank position
                rank_score = float(limit_per_sub - feed.entries.index(entry))
                topics.append(TrendTopic(
                    title=title,
                    source="reddit",
                    score=0.0,
                    raw_score=rank_score,
                    url=entry.get("link", ""),
                    fetched_at=now
                ))
            logger.info("  r/%s: %d posts", sub, len(feed.entries[:limit_per_sub]))
            time.sleep(0.3)  # Polite delay
        except Exception as e:
            logger.warning("Reddit r/%s failed: %s", sub, e)

    return topics


def fetch_hackernews(limit: int = 30) -> list:
    """
    Fetch top stories from the official HackerNews Firebase API.
    No API key required. Highly reliable.
    """
    logger.info("Fetching HackerNews top stories...")
    topics = []
    now = datetime.now(timezone.utc).isoformat()

    try:
        # Get top story IDs
        ids_resp = requests.get(
            "https://hacker-news.firebaseio.com/v0/topstories.json",
            timeout=10
        )
        ids = ids_resp.json()[:limit]

        for story_id in ids:
            try:
                item = requests.get(
                    f"https://hacker-news.firebaseio.com/v0/item/{story_id}.json",
                    timeout=5
                ).json()

                title = item.get("title", "").strip()
                score = item.get("score", 0)
                comments = item.get("descendants", 0)
                url = item.get("url", f"https://news.ycombinator.com/item?id={story_id}")

                if title and score > 50:
                    raw = float(score + comments * 3)
                    topics.append(TrendTopic(
                        title=title,
                        source="hackernews",
                        score=0.0,
                        raw_score=raw,
                        url=url,
                        fetched_at=now
                    ))
            except Exception:
                continue

        logger.info("HackerNews: fetched %d qualifying stories.", len(topics))
    except Exception as e:
        logger.error("HackerNews fetch failed: %s", e)

    return topics


def fetch_google_news(topics_list: list = None, limit_per_topic: int = 10) -> list:
    """
    Fetch Google News RSS for trending tech/AI topics.
    No API key required. Returns up to 102 results per query.
    """
    if topics_list is None:
        topics_list = [
            # Core tech
            "Artificial Intelligence",
            "Technology future",
            "ChatGPT AI",
            "Machine Learning breakthrough",
            # Viral niches — broader appeal for monetization
            "mind blowing science facts",
            "hidden truth exposed",
            "psychology tricks manipulation",
            "money saving secrets",
            "space discovery 2025",
            "did you know facts",
        ]

    logger.info("Fetching Google News RSS for %d topic queries...", len(topics_list))
    topics = []
    now = datetime.now(timezone.utc).isoformat()
    seen = set()

    for query in topics_list:
        try:
            encoded = requests.utils.quote(query)
            url = f"https://news.google.com/rss/search?q={encoded}&hl=en-US&gl=US&ceid=US:en"
            feed = feedparser.parse(url)

            for i, entry in enumerate(feed.entries[:limit_per_topic]):
                title = entry.get("title", "").strip()
                # Strip source from title (Google News appends " - Source Name")
                clean = re.sub(r"\s*-\s*[^-]+$", "", title).strip()
                if not clean or clean in seen or len(clean) < 15:
                    continue
                seen.add(clean)
                # Higher ranked results get higher score
                topics.append(TrendTopic(
                    title=clean,
                    source="google_news",
                    score=0.0,
                    raw_score=float(limit_per_topic - i),
                    url=entry.get("link", ""),
                    fetched_at=now
                ))

            logger.info("  '%s': %d articles", query, len(feed.entries[:limit_per_topic]))
            time.sleep(0.2)
        except Exception as e:
            logger.warning("Google News '%s' failed: %s", query, e)

    return topics


# ─────────────────────────────────────────────────────────────────────────────
# Deduplication
# ─────────────────────────────────────────────────────────────────────────────
def deduplicate(topics: list, threshold: int = 5) -> list:
    """Remove near-duplicate titles using simple word overlap."""
    unique = []
    seen_words = []

    for t in topics:
        words = set(re.findall(r'\w+', t.title.lower()))
        is_dupe = any(len(words & sw) / max(len(words), 1) > 0.7 for sw in seen_words)
        if not is_dupe and len(words) >= threshold:
            unique.append(t)
            seen_words.append(words)

    logger.info("Deduplicated: %d → %d unique topics.", len(topics), len(unique))
    return unique


# ─────────────────────────────────────────────────────────────────────────────
# Scorer
# ─────────────────────────────────────────────────────────────────────────────
SOURCE_WEIGHTS = {
    "reddit":      1.5,
    "hackernews":  1.3,
    "google_news": 1.0,
}

# Power words that correlate with higher Shorts engagement
VIRAL_POWER_WORDS = {
    "shocking", "secret", "hidden", "truth", "exposed", "warning",
    "banned", "illegal", "scam", "dangerous", "mind-blowing",
    "unbelievable", "insane", "scary", "terrifying", "disturbing",
    "never", "always", "nobody", "everyone", "rich", "poor",
    "money", "free", "hack", "trick", "why", "how",
    "dark", "creepy", "mystery", "conspiracy", "crazy",
}

def score_topics(topics: list) -> list:
    """
    Normalize raw scores within each source group to 0-100,
    then apply source weight multiplier.
    Additionally boost topics containing viral power words.
    """
    by_source: dict = {}
    for t in topics:
        by_source.setdefault(t.source, []).append(t)

    scored = []
    for source, group in by_source.items():
        max_raw = max((t.raw_score for t in group), default=1)
        weight = SOURCE_WEIGHTS.get(source, 1.0)
        for t in group:
            normalized = (t.raw_score / max_raw) * 100
            t.score = round(normalized * weight, 2)

            # Viral power-word boost: +15% per power word found (max +45%)
            title_words = set(re.findall(r'\w+', t.title.lower()))
            power_hits = len(title_words & VIRAL_POWER_WORDS)
            if power_hits > 0:
                boost = min(power_hits * 0.15, 0.45)
                t.score = round(t.score * (1 + boost), 2)

            scored.append(t)

    return sorted(scored, key=lambda x: x.score, reverse=True)


def filter_unique_topics(topics: list, db_path: str = DB_PATH) -> list:
    """
    Remove any topic that has already been used for video generation.
    Uses fuzzy matching via core.topic_history.
    """
    unique = []
    for t in topics:
        if not is_topic_used(t.title, db_path=db_path):
            unique.append(t)
        else:
            logger.info("  ⛔ Filtered duplicate topic: \"%s\"", t.title[:60])
    logger.info("Uniqueness filter: %d → %d topics.", len(topics), len(unique))
    return unique


# ─────────────────────────────────────────────────────────────────────────────
# Main Agent Entrypoint
# ─────────────────────────────────────────────────────────────────────────────
def run_trend_agent(geo: str = "US") -> dict:
    """
    Run the full Trend Discovery pipeline.
    Returns a dict with the selected top topic.
    Enforces topic uniqueness — never selects a previously used topic.
    """
    logger.info("=" * 60)
    logger.info("Trend Discovery Agent — Starting (geo=%s)", geo)
    logger.info("=" * 60)

    init_db()

    # Seed used_topics from upload history (one-time migration)
    seed_from_uploads()

    # Fetch from all working sources
    all_topics = []
    all_topics.extend(fetch_reddit())
    all_topics.extend(fetch_hackernews())
    all_topics.extend(fetch_google_news())

    if not all_topics:
        logger.error("No topics fetched. Using fallback.")
        fallback = "Future of Artificial Intelligence"
        if is_topic_used(fallback):
            fallback = f"Top {datetime.now().strftime('%B %Y')} Science Discoveries Nobody Talks About"
        return {"id": -1, "title": fallback, "source": "fallback", "score": 50.0, "url": ""}

    # Deduplicate (within batch) → Score → Rank
    unique_topics = deduplicate(all_topics)
    ranked = score_topics(unique_topics)

    # ── Uniqueness filter: remove any topic already used for a video ──
    never_used = filter_unique_topics(ranked)

    # If ALL topics are duplicates, try a second fetch with alternative queries
    if not never_used:
        logger.warning("All %d topics are duplicates! Trying alternative sources...", len(ranked))
        alt_topics = []
        alt_topics.extend(fetch_google_news(topics_list=[
            "bizarre facts you won't believe",
            "future predictions 2030",
            "history mysteries unsolved",
            "human body amazing facts",
            "conspiracy theories debunked",
        ]))
        alt_topics.extend(fetch_reddit(subreddits=[
            "LifeProTips", "AskScience", "Showerthoughts",
            "unpopularopinion", "YouShouldKnow",
        ]))
        if alt_topics:
            alt_unique = deduplicate(alt_topics)
            alt_ranked = score_topics(alt_unique)
            never_used = filter_unique_topics(alt_ranked)
            ranked = alt_ranked + ranked  # merge for DB storage

    # Log top 10 (from unique pool)
    display = never_used if never_used else ranked
    logger.info("─" * 60)
    logger.info("TOP 10 TRENDING TOPICS (unique only):")
    for i, t in enumerate(display[:10], 1):
        logger.info("  %2d. [%6.1f] [%-12s] %s", i, t.score, t.source, t.title[:65])
    logger.info("─" * 60)

    # Persist all to DB
    save_topics(ranked)

    # Select top unique topic
    if never_used:
        best = never_used[0]
        # Find its ID in the DB (just inserted)
        top = get_todays_top_topic()
        if top and not is_topic_used(top["title"]):
            mark_selected(top["id"])
            logger.info("SELECTED (unique): \"%s\" (source=%s, score=%.1f)", top["title"], top["source"], top["score"])
            return top
        # Fall back to in-memory best
        logger.info("SELECTED (unique, in-memory): \"%s\" (source=%s, score=%.1f)", best.title, best.source, best.score)
        return {"id": -1, "title": best.title, "source": best.source, "score": best.score, "url": best.url}

    # Absolute fallback: generate a timestamped unique topic
    fallback = f"Mind-Blowing Facts About {datetime.now().strftime('%B %Y')} Nobody Knows"
    logger.warning("Using generated fallback topic: \"%s\"", fallback)
    return {"id": -1, "title": fallback, "source": "generated_fallback", "score": 30.0, "url": ""}


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Trend Discovery Agent")
    parser.add_argument("--json", action="store_true", help="Output result as JSON")
    args = parser.parse_args()

    result = run_trend_agent()

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print("\n" + "=" * 60)
        print(f"  ✅  Top Topic : {result['title']}")
        print(f"      Source   : {result['source']}")
        print(f"      Score    : {result['score']}")
        print(f"      URL      : {result['url']}")
        print("=" * 60)
