"""
YouTube Upload Agent — Production Ready
========================================
Handles the complete upload pipeline:
  1. OAuth2 authentication (with token caching & auto-refresh)
  2. LLM-generated title, description, tags (SEO-optimized)
  3. PIL-generated thumbnail (branded 1280×720)
  4. Resumable video upload with retry + exponential backoff
  5. Thumbnail upload
  6. SQLite upload log

Setup (one-time):
  1. Go to https://console.cloud.google.com
  2. Create project → Enable YouTube Data API v3
  3. Create OAuth 2.0 credentials (Desktop App)
  4. Download as data/client_secrets.json
  5. Run: python agents/youtube_upload_agent.py --auth-only
"""

import json
import os
import sys
import time
import logging
import sqlite3
import random
import textwrap
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import httplib2
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from groq import Groq
from PIL import Image, ImageDraw, ImageFont
from dotenv import load_dotenv

load_dotenv()

# ─────────────────────────────────────────────────────────────────────────────
# Configuration
# ─────────────────────────────────────────────────────────────────────────────
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]
CLIENT_SECRETS_FILE = "data/client_secrets.json"
TOKEN_FILE = "data/youtube_token.json"
DB_PATH = "data/youtube_factory.db"
THUMBNAIL_FONT = "/System/Library/Fonts/Helvetica.ttc"

# Retry configuration
MAX_RETRIES = 5
RETRIABLE_STATUS_CODES = [500, 502, 503, 504]
RETRIABLE_EXCEPTIONS = (httplib2.HttpLib2Error, IOError)

# ─────────────────────────────────────────────────────────────────────────────
# Logging
# ─────────────────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - [UploadAgent] - %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("data/upload_log.txt", encoding="utf-8"),
    ]
)
logger = logging.getLogger("UploadAgent")


# ─────────────────────────────────────────────────────────────────────────────
# Database: Uploads Table
# ─────────────────────────────────────────────────────────────────────────────
def init_upload_db(db_path: str = DB_PATH):
    os.makedirs("data", exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS uploads (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            video_id        TEXT,
            title           TEXT,
            description     TEXT,
            tags            TEXT,
            video_path      TEXT,
            thumbnail_path  TEXT,
            youtube_url     TEXT,
            status          TEXT,
            error           TEXT,
            uploaded_at     TEXT
        )
    """)
    conn.commit()
    conn.close()


def log_upload(video_id: str, title: str, description: str, tags: list,
               video_path: str, thumbnail_path: str, status: str,
               error: str = "", db_path: str = DB_PATH):
    conn = sqlite3.connect(db_path)
    conn.execute("""
        INSERT INTO uploads
          (video_id, title, description, tags, video_path, thumbnail_path,
           youtube_url, status, error, uploaded_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        video_id,
        title,
        description,
        json.dumps(tags),
        video_path,
        thumbnail_path,
        f"https://www.youtube.com/watch?v={video_id}" if video_id else "",
        status,
        error,
        datetime.now(timezone.utc).isoformat()
    ))
    conn.commit()
    conn.close()
    logger.info("Upload logged to database: %s | status=%s", title, status)


# ─────────────────────────────────────────────────────────────────────────────
# OAuth2 Authentication
# ─────────────────────────────────────────────────────────────────────────────
def authenticate() -> object:
    """
    Authenticate using OAuth2. Returns an authorized YouTube API client.
    - On first run: opens browser for user consent → saves token
    - On subsequent runs: loads cached token, refreshes if expired
    """
    creds = None

    if not os.path.exists(CLIENT_SECRETS_FILE):
        raise FileNotFoundError(
            f"\n{'='*60}\n"
            f"client_secrets.json NOT FOUND at: {CLIENT_SECRETS_FILE}\n\n"
            f"Setup steps:\n"
            f"  1. Go to https://console.cloud.google.com\n"
            f"  2. Create project → APIs & Services → Library\n"
            f"  3. Enable 'YouTube Data API v3'\n"
            f"  4. APIs & Services → Credentials → Create Credentials → OAuth client ID\n"
            f"  5. Application type: Desktop App\n"
            f"  6. Download JSON → save as {CLIENT_SECRETS_FILE}\n"
            f"  7. Run: python agents/youtube_upload_agent.py --auth-only\n"
            f"{'='*60}"
        )

    # Load existing token
    if os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE, "r") as f:
            token_data = json.load(f)
        creds = Credentials.from_authorized_user_info(token_data, SCOPES)

    # Refresh or re-authenticate
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            logger.info("Refreshing expired OAuth token...")
            creds.refresh(Request())
        else:
            logger.info("Starting OAuth2 browser authentication flow...")
            flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRETS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)

        # Save token for future runs
        os.makedirs("data", exist_ok=True)
        with open(TOKEN_FILE, "w") as f:
            f.write(creds.to_json())
        logger.info("OAuth token saved to %s", TOKEN_FILE)

    youtube = build("youtube", "v3", credentials=creds)
    logger.info("YouTube API client authenticated successfully.")
    return youtube


# ─────────────────────────────────────────────────────────────────────────────
# Metadata Generator (LLM)
# ─────────────────────────────────────────────────────────────────────────────
METADATA_PROMPT = '''You are a YouTube Shorts SEO expert specializing in RAPID MONETIZATION.

Your goal: Maximum CTR (Click-Through Rate) + Maximum impressions for YouTube Shorts discovery.

Generate metadata for this video:
Topic: "{topic}"
Hook: "{hook_text}"
Script excerpt: "{script_excerpt}"

Return ONLY raw JSON — no markdown, no explanation.

{{
  "title": "Viral YouTube Shorts title (see rules below)",
  "description": "Engaging description (see rules below)",
  "tags": ["tag1", "tag2", ... exactly 15 tags]
}}

TITLE RULES (max 100 chars):
- Formula: [Number/Power Word] + [Specific Claim] + [Curiosity Gap]
- Good: "3 Jobs AI Already Replaced (and Yours Is Next)"
- Good: "97% of People Don't Know This About Their Brain"
- Good: "The $0.01 Trick That Saves You $10,000 a Year"
- Bad: "Shocking Truth About AI" (too vague)
- MUST include a number OR a specific claim
- Include year (2025) if the topic is time-relevant
- Use power words: Secret, Hidden, Exposed, Warning, Banned, Truth

DESCRIPTION RULES (200-350 words):
- First 2 lines are CRITICAL (shown in search/browse). Use a hook question + bold claim.
- Body: Key points from script, structured with emojis as bullets
- CTA: "Follow for Part 2" or "Drop a comment if you knew this"
- End with 5-7 relevant hashtags including #Shorts #Viral
- Include a "Watch till the end" line to boost retention signals

TAG RULES (exactly 15 tags):
- 5 broad tags (e.g., "AI", "technology", "facts")
- 5 medium tags (e.g., "artificial intelligence explained", "mind blowing facts")
- 5 long-tail tags (e.g., "AI job replacement 2025", "shocking science facts")
- All lowercase
- MUST include: "shorts", "youtube shorts" as two of the 15 tags
'''


def generate_metadata(topic: str, script: str, hook_text: str) -> dict:
    """Generate SEO-optimized title, description, and tags via Groq LLM."""
    logger.info("Generating SEO metadata via LLM...")
    client = Groq(api_key=os.environ.get("GROQ_API_KEY"))
    script_excerpt = script[:400] if script else ""

    prompt = METADATA_PROMPT.format(
        topic=topic,
        hook_text=hook_text,
        script_excerpt=script_excerpt
    )

    for attempt in range(3):
        try:
            res = client.chat.completions.create(
                messages=[{"role": "user", "content": prompt}],
                model="llama-3.1-8b-instant",
                temperature=0.8,
            )
            raw = res.choices[0].message.content.strip()
            import re
            raw = re.sub(r"^```[a-z]*\n?", "", raw)
            raw = re.sub(r"\n?```$", "", raw)
            metadata = json.loads(raw)
            logger.info("Metadata generated: \"%s\"", metadata.get("title", ""))
            logger.info("Tags: %s", ", ".join(metadata.get("tags", [])[:5]) + "...")
            return metadata
        except Exception as e:
            logger.warning("Metadata attempt %d failed: %s", attempt + 1, e)
            time.sleep(2)

    # Fallback metadata
    logger.warning("Using fallback metadata")
    return {
        "title": f"The Shocking Truth About {topic} [2025]",
        "description": (
            f"🚨 Everything you need to know about {topic}. 🚨\n\n"
            f"{script}\n\n"
            f"🔥 Watch till the end — the last part will blow your mind.\n"
            f"👉 Follow for Part 2!\n\n"
            f"#Shorts #Viral #AI #Technology #Future #Facts #Trending"
        ),
        "tags": ["shorts", "youtube shorts", "AI", "technology", "automation",
                 "future", "artificial intelligence", "machine learning", "2025",
                 "trending", "viral", "mind blowing facts", "career", "robots", "facts"]
    }


# ─────────────────────────────────────────────────────────────────────────────
# Thumbnail Generator (PIL — branded 1280×720)
# ─────────────────────────────────────────────────────────────────────────────
THUMB_PALETTES = [
    # High-contrast palettes proven for Shorts CTR
    {"bg": (10, 10, 30),   "accent": (255, 50, 50),  "text": (255, 255, 255)},   # Red alert
    {"bg": (5, 15, 40),    "accent": (0, 200, 255),  "text": (255, 255, 255)},   # Electric blue
    {"bg": (20, 5, 20),    "accent": (200, 50, 255), "text": (255, 255, 255)},   # Neon purple
    {"bg": (30, 10, 0),    "accent": (255, 160, 0),  "text": (255, 255, 255)},   # Warning orange
    {"bg": (5, 30, 5),     "accent": (0, 255, 100),  "text": (255, 255, 255)},   # Matrix green
    {"bg": (40, 0, 0),     "accent": (255, 255, 0),  "text": (255, 255, 255)},   # Danger yellow
]


def generate_thumbnail(topic: str, hook_text: str, output_path: str) -> str:
    """
    Generate a branded YouTube thumbnail (1280×720) using PIL.
    Features: gradient background, bold hook text, topic subtitle, accent bar.
    """
    W, H = 1280, 720
    palette = random.choice(THUMB_PALETTES)
    bg, accent, text_col = palette["bg"], palette["accent"], palette["text"]

    img = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(img)

    # Gradient overlay (top-left radial glow)
    for r in range(400, 0, -1):
        alpha = int(255 * (1 - r / 400) * 0.3)
        color = (accent[0], accent[1], accent[2])
        draw.ellipse([(0 - r, 0 - r), (r * 2, r * 2)], fill=color + (alpha,) if img.mode == "RGBA" else None)

    # Accent bar (left edge)
    draw.rectangle([(0, 0), (12, H)], fill=accent)

    # Diagonal lines pattern (background texture)
    for i in range(-H, W + H, 60):
        draw.line([(i, 0), (i + H, H)], fill=tuple(min(255, c + 15) for c in bg), width=1)

    def load_font(size):
        try:
            return ImageFont.truetype(THUMB_FONT if os.path.exists(THUMB_FONT := THUMBNAIL_FONT) else THUMBNAIL_FONT, size)
        except Exception:
            return ImageFont.load_default()

    # Hook text (large, centered upper area — MAX 4 WORDS for thumbnail readability)
    hook_words = hook_text.upper().split()
    if len(hook_words) > 4:
        hook_text = " ".join(hook_words[:4])  # Truncate to 4 words for visual impact
    hook_lines = textwrap.wrap(hook_text.upper(), width=14)
    y = 100
    font_hook = load_font(120)  # Larger font for bolder impact
    for line in hook_lines[:3]:
        bb = draw.textbbox((0, 0), line, font=font_hook)
        tw = bb[2] - bb[0]
        x = (W - tw) // 2
        # Stroke
        for dx in range(-5, 6):
            for dy in range(-5, 6):
                if abs(dx) + abs(dy) > 1:
                    draw.text((x + dx + 20, y + dy), line, font=font_hook, fill=(0, 0, 0))
        draw.text((x + 20, y), line, font=font_hook, fill=accent)
        y += bb[3] - bb[1] + 10

    # Horizontal accent divider
    draw.rectangle([(80, y + 20), (W - 80, y + 26)], fill=accent)
    y += 50

    # Topic subtitle
    font_topic = load_font(55)
    topic_lines = textwrap.wrap(topic, width=30)
    for line in topic_lines[:2]:
        bb = draw.textbbox((0, 0), line, font=font_topic)
        tw = bb[2] - bb[0]
        x = (W - tw) // 2
        draw.text((x + 22, y + 2), line, font=font_topic, fill=(0, 0, 0))
        draw.text((x + 20, y), line, font=font_topic, fill=text_col)
        y += bb[3] - bb[1] + 8

    # Channel watermark (bottom right)
    font_wm = load_font(32)
    wm = "AI FACTORY"
    bb = draw.textbbox((0, 0), wm, font=font_wm)
    draw.text((W - bb[2] - bb[0] - 40, H - 55), wm, font=font_wm, fill=accent)

    # Bottom accent bar
    draw.rectangle([(0, H - 8), (W, H)], fill=accent)

    img.save(output_path, "JPEG", quality=95)
    logger.info("Thumbnail saved → %s", output_path)
    return output_path


# ─────────────────────────────────────────────────────────────────────────────
# Video Upload (Resumable with Retry)
# ─────────────────────────────────────────────────────────────────────────────
def upload_video(youtube, video_path: str, title: str, description: str,
                 tags: list, category_id: str = "28") -> Optional[str]:
    """
    Upload video to YouTube using resumable upload.
    category_id 28 = Science & Technology
    Returns video_id on success, None on failure.
    """
    logger.info("Uploading video: %s", os.path.basename(video_path))
    logger.info("Title: %s", title)

    body = {
        "snippet": {
            "title": title[:100],
            "description": description,
            "tags": tags[:15],
            "categoryId": category_id,
            "defaultLanguage": "en",
            "defaultAudioLanguage": "en",
        },
        "status": {
            "privacyStatus": "private",   # Start private — change to "public" when ready
            "selfDeclaredMadeForKids": False,
            "madeForKids": False,
        }
    }

    media = MediaFileUpload(
        video_path,
        mimetype="video/mp4",
        resumable=True,
        chunksize=5 * 1024 * 1024,  # 5MB chunks
    )

    request = youtube.videos().insert(
        part=",".join(body.keys()),
        body=body,
        media_body=media
    )

    return _execute_upload_with_retry(request)


def _execute_upload_with_retry(request) -> Optional[str]:
    """Execute a resumable upload request with exponential backoff retry."""
    response = None
    error = None
    retry = 0

    while response is None:
        try:
            logger.info("  Uploading chunk... (attempt %d)", retry + 1)
            status, response = request.next_chunk()
            if status:
                pct = int(status.progress() * 100)
                logger.info("  Upload progress: %d%%", pct)
        except HttpError as e:
            if e.resp.status in RETRIABLE_STATUS_CODES:
                error = f"HTTP {e.resp.status}: {e.content}"
            else:
                logger.error("Non-retriable HTTP error: %s", e)
                raise
        except RETRIABLE_EXCEPTIONS as e:
            error = str(e)

        if error is not None:
            retry += 1
            if retry > MAX_RETRIES:
                logger.error("Max retries exceeded. Upload failed.")
                return None

            sleep_sec = random.uniform(2 ** retry, 2 ** (retry + 1))
            logger.warning("Retriable error: %s — retrying in %.1fs", error, sleep_sec)
            time.sleep(sleep_sec)
            error = None

    video_id = response.get("id")
    logger.info("✅ Video uploaded! ID: %s | URL: https://www.youtube.com/watch?v=%s", video_id, video_id)
    return video_id


# ─────────────────────────────────────────────────────────────────────────────
# Thumbnail Upload
# ─────────────────────────────────────────────────────────────────────────────
def upload_thumbnail(youtube, video_id: str, thumbnail_path: str) -> bool:
    """Upload a custom thumbnail to YouTube."""
    logger.info("Uploading thumbnail for video %s...", video_id)
    try:
        media = MediaFileUpload(thumbnail_path, mimetype="image/jpeg")
        youtube.thumbnails().set(
            videoId=video_id,
            media_body=media
        ).execute()
        logger.info("✅ Thumbnail uploaded successfully.")
        return True
    except HttpError as e:
        logger.error("Thumbnail upload failed: %s", e)
        return False


# ─────────────────────────────────────────────────────────────────────────────
# Main Upload Agent Entry Point
# ─────────────────────────────────────────────────────────────────────────────
def run_upload_agent(
    video_path: str,
    topic: str,
    script: str = "",
    hook_text: str = "",
    privacy: str = "private"
) -> dict:
    """
    Complete upload pipeline:
    1. Authenticate
    2. Generate metadata (title, description, tags)
    3. Generate thumbnail
    4. Upload video
    5. Upload thumbnail
    6. Log result

    Returns dict with video_id, url, title, status.
    """
    logger.info("=" * 60)
    logger.info("YouTube Upload Agent — Starting")
    logger.info("  Video: %s", video_path)
    logger.info("  Topic: %s", topic)
    logger.info("=" * 60)

    init_upload_db()

    if not os.path.exists(video_path):
        raise FileNotFoundError(f"Video file not found: {video_path}")

    result = {
        "video_id": None,
        "url": None,
        "title": None,
        "status": "failed",
        "error": None
    }

    # Step 1 — Authenticate
    logger.info("[1/5] Authenticating with YouTube...")
    try:
        youtube = authenticate()
    except FileNotFoundError as e:
        logger.error(str(e))
        result["error"] = str(e)
        log_upload("", "", "", [], video_path, "", "auth_failed", str(e))
        return result

    # Step 2 — Generate metadata
    logger.info("[2/5] Generating SEO metadata...")
    metadata = generate_metadata(topic, script, hook_text)
    title = metadata["title"]
    description = metadata["description"]
    tags = metadata["tags"]

    logger.info("  Title: %s", title)
    logger.info("  Tags:  %s", ", ".join(tags[:5]) + "...")

    # Step 3 — Generate thumbnail
    logger.info("[3/5] Generating thumbnail...")
    os.makedirs("output/thumbnails", exist_ok=True)
    import re
    clean = re.sub(r"[^\w]", "_", topic)[:30]
    thumb_path = f"output/thumbnails/thumb_{clean}.jpg"
    generate_thumbnail(topic, hook_text or title[:40], thumb_path)

    # Step 4 — Upload video
    logger.info("[4/5] Uploading video to YouTube...")
    try:
        video_id = upload_video(youtube, video_path, title, description, tags)
        if not video_id:
            raise RuntimeError("Upload returned no video_id")
    except Exception as e:
        error_msg = str(e)
        logger.error("Video upload failed: %s", error_msg)
        result["error"] = error_msg
        log_upload("", title, description, tags, video_path, thumb_path, "upload_failed", error_msg)
        return result

    url = f"https://www.youtube.com/watch?v={video_id}"
    result.update({"video_id": video_id, "url": url, "title": title})

    # Step 5 — Upload thumbnail
    logger.info("[5/5] Uploading thumbnail...")
    thumb_ok = upload_thumbnail(youtube, video_id, thumb_path)

    # Log final status
    status = "uploaded" if thumb_ok else "uploaded_no_thumb"
    result["status"] = status
    log_upload(video_id, title, description, tags, video_path, thumb_path, status)

    logger.info("=" * 60)
    logger.info("  UPLOAD COMPLETE")
    logger.info("  Title   : %s", title)
    logger.info("  URL     : %s", url)
    logger.info("  Status  : %s", status)
    logger.info("  Privacy : private (change to public in YouTube Studio)")
    logger.info("=" * 60)

    return result


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="YouTube Upload Agent")
    parser.add_argument("--video",       type=str, help="Path to video MP4 file")
    parser.add_argument("--topic",       type=str, default="AI Technology", help="Video topic")
    parser.add_argument("--script",      type=str, default="", help="Video script text")
    parser.add_argument("--hook",        type=str, default="", help="Hook text")
    parser.add_argument("--auth-only",   action="store_true", help="Only run authentication flow")
    parser.add_argument("--show-log",    action="store_true", help="Show recent upload log from DB")
    args = parser.parse_args()

    if args.auth_only:
        logger.info("Running authentication-only flow...")
        try:
            youtube = authenticate()
            # Verify by fetching channel info
            channel = youtube.channels().list(part="snippet", mine=True).execute()
            name = channel["items"][0]["snippet"]["title"]
            logger.info("✅ Authenticated as channel: %s", name)
        except Exception as e:
            logger.error("Auth failed: %s", e)
        sys.exit(0)

    if args.show_log:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT * FROM uploads ORDER BY id DESC LIMIT 10").fetchall()
        conn.close()
        print(f"\n{'─'*80}")
        print(f"{'ID':>4} | {'Title':<40} | {'Status':<18} | {'Uploaded At'}")
        print(f"{'─'*80}")
        for r in rows:
            print(f"{r['id']:>4} | {(r['title'] or '')[:40]:<40} | {r['status']:<18} | {r['uploaded_at']}")
        print(f"{'─'*80}\n")
        sys.exit(0)

    if not args.video:
        parser.print_help()
        print("\nExample: python agents/youtube_upload_agent.py --video output/short_video.mp4 --topic 'AI Jobs'")
        sys.exit(1)

    result = run_upload_agent(
        video_path=args.video,
        topic=args.topic,
        script=args.script,
        hook_text=args.hook,
    )

    if result["status"] in ("uploaded", "uploaded_no_thumb"):
        print(f"\n✅ SUCCESS!")
        print(f"   Title : {result['title']}")
        print(f"   URL   : {result['url']}")
    else:
        print(f"\n❌ Upload failed: {result['error']}")
