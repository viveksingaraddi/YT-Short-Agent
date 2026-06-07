"""
Autonomous YouTube Shorts Factory — Main Runner
================================================
Fully autonomous: Trend Agent selects topic → Advanced MVP generates video.
No human input required.

Usage:
  python run.py                    # auto-select trending topic
  python run.py --topic "your topic"  # override topic manually
  python run.py --dry-run          # show trend results only, no video
"""

import argparse
import logging
import sys
import os

# Ensure project root is on path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.topic_history import is_topic_used, record_topic

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - [Factory] - %(levelname)s - %(message)s"
)
logger = logging.getLogger("Factory")


def main():
    parser = argparse.ArgumentParser(description="Autonomous YouTube Shorts Factory")
    parser.add_argument("--topic", type=str, default=None,
                        help="Override topic manually (skips trend discovery)")
    parser.add_argument("--geo", type=str, default="US",
                        help="Google Trends geo code for trend discovery")
    parser.add_argument("--dry-run", action="store_true",
                        help="Run trend discovery only, do not generate video")
    args = parser.parse_args()

    # ── Step 1: Trend Discovery ──────────────────────────────────────────────
    MAX_TOPIC_RETRIES = 3

    if args.topic:
        topic = args.topic
        logger.info("Manual topic override: \"%s\"", topic)
        trend_data = {"title": topic, "source": "manual", "score": 100.0, "url": ""}

        # Validate even manual topics
        if is_topic_used(topic):
            logger.warning("⚠️  Manual topic \"%s\" was already used! Proceeding anyway.", topic)
    else:
        logger.info("=" * 60)
        logger.info("STEP 1 — Trend Discovery Agent (with uniqueness enforcement)")
        logger.info("=" * 60)

        topic = None
        trend_data = None

        for attempt in range(1, MAX_TOPIC_RETRIES + 1):
            try:
                from agents.trend_agent import run_trend_agent
                trend_data = run_trend_agent(geo=args.geo)
                candidate = trend_data["title"]

                # Double-check uniqueness (trend_agent already filters, but belt-and-suspenders)
                if is_topic_used(candidate):
                    logger.warning(
                        "  ⛔ Topic \"%s\" is a duplicate (attempt %d/%d). Retrying...",
                        candidate, attempt, MAX_TOPIC_RETRIES
                    )
                    continue

                topic = candidate
                break

            except Exception as e:
                logger.error("Trend agent failed (attempt %d): %s", attempt, e)

        if not topic:
            topic = "Future of Artificial Intelligence"
            trend_data = {"title": topic, "source": "fallback", "score": 50.0, "url": ""}
            logger.warning("All retries exhausted — using fallback topic: \"%s\"", topic)

    logger.info("")
    logger.info("  📡  Selected Topic  : %s", topic)
    logger.info("  📊  Source          : %s", trend_data.get("source", ""))
    logger.info("  🔢  Score           : %s", trend_data.get("score", ""))
    logger.info("  🔗  URL             : %s", trend_data.get("url", ""))
    logger.info("")

    if args.dry_run:
        logger.info("Dry-run mode — stopping before video generation.")
        return

    # ── Step 2: Video Generation ─────────────────────────────────────────────
    logger.info("=" * 60)
    logger.info("STEP 2 — Advanced Video Generation Pipeline")
    logger.info("=" * 60)

    # Record topic BEFORE generation so concurrent runs also see it
    record_topic(topic, source=trend_data.get("source", "unknown"))
    logger.info("  ✅ Topic recorded in uniqueness database.")

    try:
        from advanced_mvp import run_advanced_mvp, progress
        run_advanced_mvp(topic)
        
        # We need the generated metadata for upload
        video_path = progress.get("video_path")
        hook_text = progress.get("hook_text", "")
        script = progress.get("script", "")
        
        # ── Step 3: YouTube Upload ───────────────────────────────────────────
        logger.info("=" * 60)
        logger.info("STEP 3 — YouTube Upload Agent")
        logger.info("=" * 60)
        
        from agents.youtube_upload_agent import run_upload_agent
        upload_result = run_upload_agent(
            video_path=video_path,
            topic=topic,
            script=script,
            hook_text=hook_text,
            privacy="private"
        )
        logger.info("Upload Status: %s", upload_result.get("status"))

        # ── Step 4: Analytics Update ─────────────────────────────────────────
        logger.info("=" * 60)
        logger.info("STEP 4 — Analytics DB Update")
        logger.info("=" * 60)
        from agents.analytics_agent import run_analytics_extraction
        run_analytics_extraction()

    except Exception as e:
        logger.error("Pipeline failed: %s", e)
        import traceback
        traceback.print_exc()
        sys.exit(1)

    logger.info("")
    logger.info("=" * 60)
    logger.info("  FACTORY RUN COMPLETE & UPLOADED")
    logger.info("  Check dashboard: http://localhost:8000")
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
