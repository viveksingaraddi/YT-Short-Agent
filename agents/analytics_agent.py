"""
Analytics Agent — Track and Report YouTube Performance
======================================================
1. Fetches channel and video-level metrics using YouTube Analytics API
2. Stores historical daily snapshots in SQLite
3. Generates a weekly markdown performance report
"""

import os
import sqlite3
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

from googleapiclient.discovery import build

# Import authentication from upload agent
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agents.youtube_upload_agent import authenticate, DB_PATH

# ─────────────────────────────────────────────────────────────────────────────
# Logging
# ─────────────────────────────────────────────────────────────────────────────
os.makedirs("data", exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - [AnalyticsAgent] - %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("data/analytics_log.txt", encoding="utf-8")
    ]
)
logger = logging.getLogger("AnalyticsAgent")


# ─────────────────────────────────────────────────────────────────────────────
# Database Init
# ─────────────────────────────────────────────────────────────────────────────
def init_analytics_db(db_path: str = DB_PATH):
    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS analytics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT,
            video_id TEXT,
            views INTEGER,
            likes INTEGER,
            comments INTEGER,
            shares INTEGER,
            avg_view_duration INTEGER
        )
    """)
    conn.commit()
    conn.close()


# ─────────────────────────────────────────────────────────────────────────────
# Fetch Analytics
# ─────────────────────────────────────────────────────────────────────────────
def fetch_analytics_for_video(youtube_core, video_id: str) -> dict:
    """Fetch real-time core metrics for a specific video using Data API v3."""
    try:
        response = youtube_core.videos().list(
            part="statistics",
            id=video_id
        ).execute()

        items = response.get("items", [])
        if not items:
            return {"views": 0, "likes": 0, "comments": 0, "shares": 0, "avg_view_duration": 0}

        stats = items[0].get("statistics", {})
        return {
            "views": int(stats.get("viewCount", 0)),
            "likes": int(stats.get("likeCount", 0)),
            "comments": int(stats.get("commentCount", 0)),
            "shares": 0,  # Data API v3 doesn't provide shares directly
            "avg_view_duration": 0  # Requires Analytics API (delayed by 48h)
        }
    except Exception as e:
        logger.error("Failed to fetch real-time stats for %s: %s", video_id, e)
        return {"views": 0, "likes": 0, "comments": 0, "shares": 0, "avg_view_duration": 0}


def run_analytics_extraction():
    """
    Extract analytics for all uploaded videos and store them in the database.
    """
    logger.info("=" * 60)
    logger.info("Starting Analytics Extraction")
    logger.info("=" * 60)

    init_analytics_db()
    
    try:
        youtube_core = authenticate()
    except Exception as e:
        logger.error("Failed to authenticate YouTube API: %s", e)
        return

    # Use the last 7 days as the range (YouTube analytics are typically delayed by 1-2 days)
    end_date = (datetime.now(timezone.utc) - timedelta(days=2)).strftime("%Y-%m-%d")
    start_date = (datetime.now(timezone.utc) - timedelta(days=9)).strftime("%Y-%m-%d")
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    
    # Get all videos we have uploaded
    try:
        cursor = conn.execute("SELECT video_id, title FROM uploads WHERE status='uploaded' OR status='uploaded_no_thumb'")
        uploaded_videos = cursor.fetchall()
    except sqlite3.OperationalError:
        logger.warning("Uploads table does not exist or has no videos yet.")
        uploaded_videos = []

    logger.info("Found %d uploaded videos to analyze.", len(uploaded_videos))

    for row in uploaded_videos:
        video_id = row["video_id"]
        title = row["title"]
        if not video_id:
            continue
            
        logger.info("Fetching real-time analytics for: %s", title)
        metrics = fetch_analytics_for_video(youtube_core, video_id)
        
        # Insert into database
        conn.execute("""
            INSERT INTO analytics (date, video_id, views, likes, comments, shares, avg_view_duration)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            today_str, video_id,
            metrics["views"], metrics["likes"], metrics["comments"],
            metrics["shares"], metrics["avg_view_duration"]
        ))
    
    conn.commit()
    conn.close()
    logger.info("Analytics extraction complete and saved to database.")

    # Feed performance data    # 4. Update adaptive scheduler slots
    try:
        update_slot_performance_from_analytics(youtube_core)
    except Exception as e:
        logger.warning("Slot performance update failed (non-fatal): %s", e)


def update_slot_performance_from_analytics(youtube_core):
    """
    Reads 7-day views + watch-time for every video in slot_performance
    and updates the rows so the adaptive scheduler can rank upload hours.
    """
    import sys, os as _os
    sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
    SCHEDULE_DB = "data/schedule_performance.db"

    if not _os.path.exists(SCHEDULE_DB):
        return   # Scheduler not yet initialised

    end_date   = (datetime.now(timezone.utc) - timedelta(days=2)).strftime("%Y-%m-%d")
    start_date = (datetime.now(timezone.utc) - timedelta(days=9)).strftime("%Y-%m-%d")

    conn = sqlite3.connect(SCHEDULE_DB)
    rows = conn.execute(
        "SELECT id, video_id FROM slot_performance WHERE video_id != '' AND views_7d = 0"
    ).fetchall()
    conn.close()

    if not rows:
        logger.info("[SlotPerf] No pending slot rows to update.")
        return

    logger.info("[SlotPerf] Updating %d slot rows with 7-day analytics...", len(rows))
    for row_id, video_id in rows:
        try:
            resp = youtube_core.videos().list(
                part="statistics",
                id=video_id
            ).execute()
            
            items = resp.get("items", [])
            views_7d = 0
            watch_time = 0
            if items:
                stats = items[0].get("statistics", {})
                views_7d = int(stats.get("viewCount", 0))
                
            # Note: watch_time is unavailable via Data API v3, setting to 0. 
            # Scheduler will rank purely by views.

            conn2 = sqlite3.connect(SCHEDULE_DB)
            conn2.execute(
                "UPDATE slot_performance SET views_7d=?, watch_time=? WHERE id=?",
                (views_7d, watch_time, row_id)
            )
            conn2.commit()
            conn2.close()
            logger.info("  [SlotPerf] video=%s views_7d=%d", video_id, views_7d)
        except Exception as e:
            logger.warning("  [SlotPerf] Failed for %s: %s", video_id, e)


# ─────────────────────────────────────────────────────────────────────────────
# Generate Report
# ─────────────────────────────────────────────────────────────────────────────
def generate_weekly_report():
    """Reads analytics DB and generates a markdown report."""
    logger.info("Generating Weekly Analytics Report...")
    os.makedirs("output/reports", exist_ok=True)
    report_path = f"output/reports/analytics_report_{datetime.now().strftime('%Y%m%d')}.md"
    
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    
    try:
        # Get latest stats for each video
        cursor = conn.execute("""
            SELECT u.title, u.video_id, a.views, a.likes, a.comments, a.avg_view_duration
            FROM uploads u
            LEFT JOIN analytics a ON u.video_id = a.video_id
            WHERE a.id IN (
                SELECT MAX(id) FROM analytics GROUP BY video_id
            )
            ORDER BY a.views DESC
        """)
        stats = cursor.fetchall()
    except Exception as e:
        logger.warning("Could not generate report from DB: %s", e)
        stats = []

    conn.close()

    total_views = sum(row["views"] or 0 for row in stats)
    total_likes = sum(row["likes"] or 0 for row in stats)

    with open(report_path, "w", encoding="utf-8") as f:
        f.write("# Weekly YouTube Analytics Report 📈\n\n")
        f.write(f"**Date:** {datetime.now().strftime('%Y-%m-%d')}\n\n")
        
        f.write("## 🚀 Channel Overview\n")
        f.write(f"- **Total Tracked Views:** {total_views}\n")
        f.write(f"- **Total Tracked Likes:** {total_likes}\n")
        f.write(f"- **Total Videos Uploaded:** {len(stats)}\n\n")
        
        f.write("## 🏆 Top Performing Videos\n")
        f.write("| Rank | Title | Views | Likes | Comments | Avg. Duration (sec) |\n")
        f.write("|---|---|---|---|---|---|\n")
        
        for i, row in enumerate(stats[:10]):
            title = (row["title"] or "Unknown")[:40] + "..." if len(row["title"] or "") > 40 else row["title"]
            f.write(f"| {i+1} | {title} | {row['views']} | {row['likes']} | {row['comments']} | {row['avg_view_duration']} |\n")

    logger.info("✅ Report generated: %s", report_path)


if __name__ == "__main__":
    run_analytics_extraction()
    generate_weekly_report()
