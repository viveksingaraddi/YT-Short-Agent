"""
Content Optimization Agent
==========================
Analyzes historical performance data from SQLite to detect patterns in:
- High-performing topics
- Best performing hooks
- Optimal posting times
Uses an LLM to generate actionable recommendations for future videos.
"""

import os
import sqlite3
import json
import logging
from datetime import datetime
from pathlib import Path

from groq import Groq
from dotenv import load_dotenv

# Import DB path
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agents.youtube_upload_agent import DB_PATH

load_dotenv()

# ─────────────────────────────────────────────────────────────────────────────
# Logging
# ─────────────────────────────────────────────────────────────────────────────
os.makedirs("data", exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - [Optimization] - %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("data/optimization_log.txt", encoding="utf-8")
    ]
)
logger = logging.getLogger("Optimization")


# ─────────────────────────────────────────────────────────────────────────────
# Database Extraction
# ─────────────────────────────────────────────────────────────────────────────
def get_performance_data() -> list:
    """Fetch the latest performance data for all uploaded videos."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    
    # Safely try to fetch data. If tables don't exist, return empty.
    try:
        cursor = conn.execute("""
            SELECT 
                u.video_id, 
                u.title, 
                u.description, 
                u.tags, 
                u.uploaded_at,
                MAX(a.views) as max_views,
                MAX(a.likes) as max_likes,
                MAX(a.avg_view_duration) as max_retention
            FROM uploads u
            LEFT JOIN analytics a ON u.video_id = a.video_id
            WHERE u.status IN ('uploaded', 'uploaded_no_thumb')
            GROUP BY u.video_id
            ORDER BY max_views DESC
        """)
        rows = cursor.fetchall()
        data = [dict(r) for r in rows]
    except sqlite3.OperationalError as e:
        logger.warning("Database error (maybe no tables yet?): %s", e)
        data = []
    finally:
        conn.close()
        
    return data


# ─────────────────────────────────────────────────────────────────────────────
# AI Analysis
# ─────────────────────────────────────────────────────────────────────────────
OPTIMIZATION_PROMPT = '''You are an elite YouTube Shorts Strategist.
Analyze the following performance data from our recent YouTube Shorts.

Data:
{data_json}

Your task is to identify patterns and provide concrete recommendations.
Focus on:
1. What topics/tags are driving the most views and retention?
2. What types of titles/hooks are working best?
3. What is the optimal posting time based on the highest-performing videos? (Parse 'uploaded_at' timestamps)

Return ONLY raw JSON in this format:
{{
  "analysis": "A 2-3 sentence summary of what is working and what is failing.",
  "top_topics": ["topic1", "topic2"],
  "best_posting_time": "e.g., 14:00 UTC",
  "recommendations": [
    "Recommendation 1 (specific hook idea)",
    "Recommendation 2 (specific topic idea)",
    "Recommendation 3 (pacing/retention idea)"
  ],
  "next_video_ideas": [
    {{"topic": "Idea 1", "hook": "Hook for idea 1"}},
    {{"topic": "Idea 2", "hook": "Hook for idea 2"}}
  ]
}}
'''

def generate_recommendations(data: list) -> dict:
    if not data:
        logger.warning("No data available to optimize. Generating generic recommendations.")
        return {
            "analysis": "No historical data available. Start uploading videos to gather analytics.",
            "top_topics": ["AI", "Future Tech", "Money"],
            "best_posting_time": "15:00 UTC",
            "recommendations": ["Post daily to gather data.", "Test polarizing hooks.", "Keep videos under 60s."],
            "next_video_ideas": [{"topic": "AI replacing jobs", "hook": "Is your job safe?"}]
        }

    # Clean data to reduce token count (only take top 50 videos)
    clean_data = []
    for d in data[:50]:
        # Extract hook from the first line of description if available
        desc = d["description"] or ""
        hook = desc.split('\\n')[0][:100] if desc else d["title"]
        
        clean_data.append({
            "title": d["title"],
            "hook": hook,
            "tags": json.loads(d["tags"]) if d["tags"] else [],
            "uploaded_at": d["uploaded_at"],
            "views": d["max_views"] or 0,
            "retention_sec": d["max_retention"] or 0
        })

    logger.info("Analyzing %d videos for optimization...", len(clean_data))
    client = Groq(api_key=os.environ.get("GROQ_API_KEY"))
    prompt = OPTIMIZATION_PROMPT.format(data_json=json.dumps(clean_data, indent=2))

    for attempt in range(3):
        try:
            res = client.chat.completions.create(
                messages=[{"role": "user", "content": prompt}],
                model="llama-3.1-8b-instant",
                temperature=0.7,
            )
            raw = res.choices[0].message.content.strip()
            import re
            raw = re.sub(r"^```[a-z]*\n?", "", raw)
            raw = re.sub(r"\n?```$", "", raw)
            result = json.loads(raw)
            logger.info("Optimization recommendations generated successfully.")
            return result
        except Exception as e:
            logger.warning("Attempt %d failed: %s", attempt + 1, e)
    
    raise RuntimeError("Failed to generate optimization recommendations from LLM.")


# ─────────────────────────────────────────────────────────────────────────────
# Report Generation
# ─────────────────────────────────────────────────────────────────────────────
def save_optimization_report(recommendations: dict):
    os.makedirs("output/reports", exist_ok=True)
    report_path = f"output/reports/optimization_report_{datetime.now().strftime('%Y%m%d')}.md"
    
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("# 🧠 AI Content Optimization Report\n\n")
        f.write(f"**Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")
        
        f.write("## 📊 Performance Analysis\n")
        f.write(f"{recommendations.get('analysis', '')}\n\n")
        
        f.write("## 🎯 Winning Formulas\n")
        f.write(f"- **Top Topics:** {', '.join(recommendations.get('top_topics', []))}\n")
        f.write(f"- **Optimal Posting Time:** {recommendations.get('best_posting_time', '')}\n\n")
        
        f.write("## 💡 Strategy Recommendations\n")
        for i, rec in enumerate(recommendations.get('recommendations', [])):
            f.write(f"{i+1}. {rec}\n")
        f.write("\n")
        
        f.write("## 🚀 Next Video Ideas (Ready for Pipeline)\n")
        f.write("| Topic | Suggested Hook |\n")
        f.write("|---|---|\n")
        for idea in recommendations.get('next_video_ideas', []):
            f.write(f"| {idea.get('topic', '')} | {idea.get('hook', '')} |\n")
            
    logger.info("✅ Optimization report saved: %s", report_path)


def run_optimization_agent():
    logger.info("=" * 60)
    logger.info("Starting Content Optimization Agent")
    logger.info("=" * 60)
    
    data = get_performance_data()
    recs = generate_recommendations(data)
    save_optimization_report(recs)
    
    return recs


if __name__ == "__main__":
    run_optimization_agent()
