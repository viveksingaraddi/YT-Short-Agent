"""
Scheduler Agent — Smart Multi-Slot Daily Content Factory
=========================================================
Publishes 3 Shorts per day at retention-optimal times.

Phase 1 (default):
  Weekdays  → 09:00, 13:00, 20:00
  Weekends  → 10:00, 14:00, 21:00  (Fri/Sat/Sun: later, peak leisure hours)

Phase 2 (adaptive — auto-enabled after 7+ days of analytics data):
  Learns the best 3 upload times per day-of-week from YouTube Analytics.
  Re-optimises every Sunday and updates the live schedule automatically.

Features:
  - 3 independent Short pipelines per day (different trending topics)
  - Per-slot topic generation → video render → upload
  - Analytics-driven adaptive time optimisation
  - Day-of-week aware (special Fri/Sat/Sun slots)
  - SQLite-backed upload history & slot performance tracking
  - Full retry logic & detailed logging
"""

import os
import sys
import json
import time
import sqlite3
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional, List, Dict

import schedule
from dotenv import load_dotenv

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agents.trend_agent import run_trend_agent
from advanced_mvp import run_advanced_mvp, progress as mvp_progress
from agents.youtube_upload_agent import run_upload_agent, DB_PATH
from agents.analytics_agent import run_analytics_extraction, generate_weekly_report

load_dotenv()

# ─────────────────────────────────────────────────────────────────────────────
# Configuration
# ─────────────────────────────────────────────────────────────────────────────
MAX_RETRIES      = int(os.getenv("MAX_RETRIES", "3"))
RETRY_DELAY      = int(os.getenv("RETRY_DELAY_SECONDS", "30"))
AUTO_UPLOAD      = os.getenv("AUTO_UPLOAD", "false").lower() == "true"
UPLOAD_PRIVACY   = os.getenv("UPLOAD_PRIVACY", "private")
ADAPTIVE_ENABLED = os.getenv("ADAPTIVE_SCHEDULE", "true").lower() == "true"

# Minimum uploads needed before adaptive scheduling kicks in
ADAPTIVE_MIN_DAYS = int(os.getenv("ADAPTIVE_MIN_DAYS", "7"))

# ── Default fixed slots (24h HH:MM) ──────────────────────────────────────────
# Weekday (Mon-Thu)
WEEKDAY_SLOTS = ["09:00", "13:00", "20:00"]
# Weekend/leisure (Fri-Sun) — shifted later for peak leisure engagement
WEEKEND_SLOTS = ["10:00", "14:00", "21:00"]

SLOT_LABELS = ["Morning", "Afternoon", "Evening"]

# ─────────────────────────────────────────────────────────────────────────────
# Logging
# ─────────────────────────────────────────────────────────────────────────────
os.makedirs("data", exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - [Scheduler] - %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("data/scheduler.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger("Scheduler")

# ─────────────────────────────────────────────────────────────────────────────
# Slot Performance DB (tracks views per upload-hour to learn best times)
# ─────────────────────────────────────────────────────────────────────────────
SCHEDULE_DB = "data/schedule_performance.db"


def _init_schedule_db():
    conn = sqlite3.connect(SCHEDULE_DB)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS slot_performance (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            date        TEXT NOT NULL,
            weekday     INTEGER NOT NULL,   -- 0=Mon … 6=Sun
            slot_label  TEXT NOT NULL,
            upload_hour INTEGER NOT NULL,
            video_id    TEXT,
            views_24h   INTEGER DEFAULT 0,
            views_48h   INTEGER DEFAULT 0,
            views_7d    INTEGER DEFAULT 0,
            watch_time  INTEGER DEFAULT 0   -- seconds
        );
        CREATE TABLE IF NOT EXISTS adaptive_schedule (
            weekday      INTEGER PRIMARY KEY,   -- 0=Mon … 6=Sun
            slot_times   TEXT NOT NULL,         -- JSON list of HH:MM strings
            last_updated TEXT NOT NULL
        );
    """)
    conn.commit()
    conn.close()


def _log_slot(date_str: str, weekday: int, label: str, hour: int, video_id: str = ""):
    _init_schedule_db()
    conn = sqlite3.connect(SCHEDULE_DB)
    conn.execute(
        "INSERT INTO slot_performance (date, weekday, slot_label, upload_hour, video_id) "
        "VALUES (?, ?, ?, ?, ?)",
        (date_str, weekday, label, hour, video_id),
    )
    conn.commit()
    conn.close()


def _get_adaptive_slots(weekday: int) -> Optional[List[str]]:
    """Return learnt optimal slot times for a given weekday, or None if not ready."""
    _init_schedule_db()
    conn = sqlite3.connect(SCHEDULE_DB)
    row = conn.execute(
        "SELECT slot_times FROM adaptive_schedule WHERE weekday=?", (weekday,)
    ).fetchone()
    conn.close()
    if row:
        return json.loads(row[0])
    return None


def _save_adaptive_slots(weekday: int, slots: List[str]):
    _init_schedule_db()
    conn = sqlite3.connect(SCHEDULE_DB)
    conn.execute(
        "INSERT OR REPLACE INTO adaptive_schedule (weekday, slot_times, last_updated) "
        "VALUES (?, ?, ?)",
        (weekday, json.dumps(slots), datetime.now().isoformat()),
    )
    conn.commit()
    conn.close()


# ─────────────────────────────────────────────────────────────────────────────
# Adaptive Schedule Optimiser
# ─────────────────────────────────────────────────────────────────────────────
def _optimise_schedule():
    """
    Analyse slot_performance history.
    For each weekday, find the 3 hours with the highest avg 7-day views.
    Update adaptive_schedule table accordingly.
    Runs every Sunday night.
    """
    logger.info("[AdaptiveSchedule] Starting weekly optimisation...")
    _init_schedule_db()
    conn = sqlite3.connect(SCHEDULE_DB)

    # Need at least ADAPTIVE_MIN_DAYS * 3 rows of data
    total_rows = conn.execute("SELECT COUNT(*) FROM slot_performance").fetchone()[0]
    if total_rows < ADAPTIVE_MIN_DAYS * 3:
        logger.info(
            "[AdaptiveSchedule] Not enough data yet (%d rows, need %d). "
            "Keeping fixed schedule.",
            total_rows, ADAPTIVE_MIN_DAYS * 3,
        )
        conn.close()
        return

    for weekday in range(7):
        # Average 7-day views grouped by upload_hour
        rows = conn.execute("""
            SELECT upload_hour, AVG(views_7d) as avg_views, COUNT(*) as cnt
            FROM slot_performance
            WHERE weekday = ? AND views_7d > 0
            GROUP BY upload_hour
            ORDER BY avg_views DESC
        """, (weekday,)).fetchall()

        if len(rows) < 3:
            logger.info(
                "[AdaptiveSchedule] Weekday %d: not enough hourly data, skipping.", weekday
            )
            continue

        # Pick top 3 hours, ensure they're at least 3 hours apart
        chosen_hours = []
        for row in rows:
            hour = row[0]
            if all(abs(hour - h) >= 3 for h in chosen_hours):
                chosen_hours.append(hour)
            if len(chosen_hours) == 3:
                break

        # Fallback: just take top 3 regardless of spacing
        if len(chosen_hours) < 3:
            chosen_hours = [r[0] for r in rows[:3]]

        chosen_hours.sort()
        slot_times = [f"{h:02d}:00" for h in chosen_hours]
        _save_adaptive_slots(weekday, slot_times)
        logger.info(
            "[AdaptiveSchedule] Weekday %d → optimal slots: %s",
            weekday, slot_times,
        )

    conn.close()
    logger.info("[AdaptiveSchedule] ✅ Optimisation complete.")


def _update_slot_views(video_id: str, views_7d: int, watch_time: int):
    """Update 7-day view count for a slot record."""
    _init_schedule_db()
    conn = sqlite3.connect(SCHEDULE_DB)
    conn.execute(
        "UPDATE slot_performance SET views_7d=?, watch_time=? WHERE video_id=?",
        (views_7d, watch_time, video_id),
    )
    conn.commit()
    conn.close()


# ─────────────────────────────────────────────────────────────────────────────
# Get Today's Upload Slots
# ─────────────────────────────────────────────────────────────────────────────
def get_todays_slots() -> List[str]:
    """
    Returns today's 3 upload time strings (HH:MM).
    Priority: adaptive > weekend override > weekday default.
    """
    now = datetime.now()
    weekday = now.weekday()  # 0=Mon, 5=Sat, 6=Sun
    is_weekend = weekday >= 4  # Fri=4, Sat=5, Sun=6

    # Try adaptive schedule first
    if ADAPTIVE_ENABLED:
        adaptive = _get_adaptive_slots(weekday)
        if adaptive:
            logger.info("[Scheduler] Using ADAPTIVE slots for weekday %d: %s", weekday, adaptive)
            return adaptive

    # Fall back to fixed slots
    slots = WEEKEND_SLOTS if is_weekend else WEEKDAY_SLOTS
    logger.info(
        "[Scheduler] Using %s slots: %s",
        "WEEKEND" if is_weekend else "WEEKDAY", slots,
    )
    return slots


# ─────────────────────────────────────────────────────────────────────────────
# Retry Wrapper
# ─────────────────────────────────────────────────────────────────────────────
def run_with_retry(func, name: str, *args, **kwargs):
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            logger.info("  [%s] Attempt %d/%d", name, attempt, MAX_RETRIES)
            return func(*args, **kwargs)
        except Exception as e:
            logger.error("  [%s] Failed: %s", name, e)
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_DELAY)
            else:
                raise


# ─────────────────────────────────────────────────────────────────────────────
# Single Short Pipeline (one slot)
# ─────────────────────────────────────────────────────────────────────────────
def run_single_short(slot_label: str):
    """
    Full pipeline for one Short:
      Trend → Script → Voice → Images → Video → Upload → Log
    """
    now = datetime.now()
    date_str = now.strftime("%Y-%m-%d")
    weekday = now.weekday()
    upload_hour = now.hour

    logger.info("─" * 60)
    logger.info("▶ SLOT [%s] starting at %s", slot_label, now.strftime("%H:%M:%S"))
    logger.info("─" * 60)

    try:
        # 1. Trend discovery
        trend_data = run_with_retry(run_trend_agent, "TrendAgent")
        topic = trend_data["title"]
        logger.info("  Topic: %s", topic)

        # 2–5. Video pipeline
        run_with_retry(run_advanced_mvp, "VideoPipeline", topic)

        video_path = mvp_progress.get("video_path", "")
        hook_text  = mvp_progress.get("hook_text", "")
        script     = mvp_progress.get("script", "")

        if not video_path or not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        logger.info("  ✅ Video ready: %s", video_path)

        # 6. Upload
        video_id = ""
        if AUTO_UPLOAD:
            upload_result = run_with_retry(
                run_upload_agent, "UploadAgent",
                video_path=video_path,
                topic=topic,
                script=script,
                hook_text=hook_text,
                privacy=UPLOAD_PRIVACY,
            )
            video_id = upload_result.get("video_id", "")
            logger.info("  ✅ Uploaded. video_id=%s status=%s",
                        video_id, upload_result.get("status"))
        else:
            logger.info("  AUTO_UPLOAD=false — skipping upload.")

        # 7. Log slot for adaptive learning
        _log_slot(date_str, weekday, slot_label, upload_hour, video_id)

        logger.info("▶ SLOT [%s] COMPLETE", slot_label)

    except Exception as e:
        logger.error("▶ SLOT [%s] FAILED: %s", slot_label, e)


# ─────────────────────────────────────────────────────────────────────────────
# Daily 3-Short Factory
# ─────────────────────────────────────────────────────────────────────────────
def run_all_three_slots():
    """
    Called once per day at the FIRST slot time.
    Executes all 3 shorts sequentially (each takes ~3 min to generate).
    Each is uploaded at the correct scheduled time by waiting between them.
    """
    logger.info("=" * 60)
    logger.info("🎬 DAILY FACTORY — %s", datetime.now().strftime("%A %Y-%m-%d"))
    logger.info("=" * 60)

    slots = get_todays_slots()  # e.g. ["09:00", "13:00", "20:00"]

    for i, slot_time in enumerate(slots):
        label = SLOT_LABELS[i] if i < len(SLOT_LABELS) else f"Slot{i+1}"

        # Wait until the scheduled slot time
        now = datetime.now()
        target_h, target_m = map(int, slot_time.split(":"))
        target_dt = now.replace(hour=target_h, minute=target_m, second=0, microsecond=0)

        if target_dt < now:
            # Slot time already passed (shouldn't happen on first slot)
            logger.warning("  [%s] Slot time %s already passed — running immediately.", label, slot_time)
        else:
            wait_secs = (target_dt - now).total_seconds()
            logger.info(
                "  [%s] Waiting %.0f seconds until %s...",
                label, wait_secs, slot_time,
            )
            time.sleep(max(0, wait_secs))

        run_single_short(label)

    # Analytics extraction after all slots complete
    logger.info("[Analytics] Extracting daily analytics...")
    try:
        run_with_retry(run_analytics_extraction, "AnalyticsExtraction")
    except Exception as e:
        logger.warning("Analytics extraction failed (non-fatal): %s", e)

    # Weekly report + schedule optimisation on Sunday
    if datetime.now().weekday() == 6:
        logger.info("[Analytics] Sunday → generating weekly report & optimising schedule...")
        try:
            generate_weekly_report()
        except Exception as e:
            logger.warning("Weekly report failed: %s", e)
        if ADAPTIVE_ENABLED:
            _optimise_schedule()

    logger.info("=" * 60)
    logger.info("✅ ALL 3 SLOTS COMPLETE")
    logger.info("=" * 60)


# ─────────────────────────────────────────────────────────────────────────────
# Scheduler Bootstrap
# ─────────────────────────────────────────────────────────────────────────────
def _schedule_today():
    """
    Schedule today's 3-short batch to kick off at the first slot time.
    Called once at startup and once at midnight each day.
    """
    schedule.clear("daily_batch")
    slots = get_todays_slots()
    first_slot = slots[0]  # everything else is handled inside run_all_three_slots()

    logger.info("[Scheduler] Today's slots: %s  (batch starts at %s)", slots, first_slot)
    schedule.every().day.at(first_slot).do(run_all_three_slots).tag("daily_batch")


def run_scheduler():
    """Blocking scheduler loop."""
    _init_schedule_db()
    _schedule_today()

    # Re-schedule at midnight so weekend→weekday transitions update slots
    schedule.every().day.at("00:01").do(_schedule_today)

    # Weekly optimiser standalone trigger (in case the Sunday run missed)
    if ADAPTIVE_ENABLED:
        schedule.every().sunday.at("23:30").do(_optimise_schedule)

    logger.info("[Scheduler] ✅ Running. Press Ctrl+C to exit.")
    logger.info("[Scheduler] AUTO_UPLOAD=%s | PRIVACY=%s | ADAPTIVE=%s",
                AUTO_UPLOAD, UPLOAD_PRIVACY, ADAPTIVE_ENABLED)

    while True:
        schedule.run_pending()
        time.sleep(30)


# ─────────────────────────────────────────────────────────────────────────────
# Entry Point
# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="YouTube Shorts Smart Scheduler")
    parser.add_argument("--run-now",    action="store_true", help="Run all 3 slots immediately")
    parser.add_argument("--run-slot",   choices=["morning", "afternoon", "evening"],
                        help="Run a single slot immediately")
    parser.add_argument("--optimise",   action="store_true",
                        help="Run adaptive schedule optimisation now (requires 7+ days data)")
    parser.add_argument("--show-slots", action="store_true",
                        help="Print today's scheduled upload times and exit")
    args = parser.parse_args()

    if args.show_slots:
        slots = get_todays_slots()
        day = datetime.now().strftime("%A")
        print(f"\n📅 {day}'s upload schedule:")
        for label, t in zip(SLOT_LABELS, slots):
            print(f"   {label:12s} → {t}")
        sys.exit(0)

    if args.optimise:
        _optimise_schedule()
        sys.exit(0)

    if args.run_now:
        logger.info("Manual override: running all 3 slots now.")
        run_all_three_slots()

    elif args.run_slot:
        label_map = {"morning": "Morning", "afternoon": "Afternoon", "evening": "Evening"}
        run_single_short(label_map[args.run_slot])

    run_scheduler()
