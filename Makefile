# ══════════════════════════════════════════════════════════════════════════════
# YouTube Agent — Makefile
# All project commands in one place. Run with: make <target>
# ══════════════════════════════════════════════════════════════════════════════

PYTHON  = venv/bin/python
PIP     = venv/bin/pip
UVICORN = venv/bin/uvicorn

# ─────────────────────────────────────────────────────────────────────────────
# Setup
# ─────────────────────────────────────────────────────────────────────────────

## Create virtual environment and install all dependencies
install:
	python3 -m venv venv
	$(PIP) install --upgrade pip
	$(PIP) install -r requirements.txt

## Install/upgrade a single package (e.g. make pip pkg=moviepy)
pip:
	$(PIP) install --upgrade $(pkg)

# ─────────────────────────────────────────────────────────────────────────────
# Core Pipeline
# ─────────────────────────────────────────────────────────────────────────────

## Run the full pipeline (auto-topic): trend → script → video → upload
run:
	$(PYTHON) run.py

## Run with a custom topic (e.g. make topic topic="Why most people stay broke")
topic:
	$(PYTHON) run.py --topic "$(topic)"

## Generate a video only (no upload). e.g: make video topic="Money mindset"
video:
	$(PYTHON) advanced_mvp.py "$(topic)"

# ─────────────────────────────────────────────────────────────────────────────
# Dashboard (Web UI)
# ─────────────────────────────────────────────────────────────────────────────

## Start the live dashboard on http://localhost:8000
dashboard:
	$(UVICORN) app:app --port 8000 --reload

## Start dashboard on a custom port (e.g. make serve port=8080)
serve:
	$(UVICORN) app:app --port $(port) --reload

# ─────────────────────────────────────────────────────────────────────────────
# Agents
# ─────────────────────────────────────────────────────────────────────────────

## Start the 3-slot daily scheduler (runs 24/7, uploads at optimal times)
scheduler:
	$(PYTHON) agents/scheduler_agent.py

## Pull real-time analytics from YouTube and update the dashboard database
analytics:
	$(PYTHON) agents/analytics_agent.py

## Run trend discovery to find today's viral topics
trends:
	$(PYTHON) agents/trend_agent.py

## Run the A/B title & thumbnail optimization agent
optimize:
	$(PYTHON) agents/optimization_agent.py

## Upload the most recent video in output/ to YouTube (private by default)
upload:
	$(PYTHON) -c "\
from agents.youtube_upload_agent import run_upload_agent; \
import glob, os; \
videos = sorted(glob.glob('output/short_*.mp4'), key=os.path.getmtime, reverse=True); \
print('Uploading:', videos[0]); \
r = run_upload_agent(video_path=videos[0], topic='Auto Upload', script='', hook_text='', privacy='private'); \
print(r)"

# ─────────────────────────────────────────────────────────────────────────────
# Utilities
# ─────────────────────────────────────────────────────────────────────────────

## Clean all generated output files (videos, voice, BGM). Keeps thumbnails.
clean:
	rm -f output/short_*.mp4
	rm -f output/voice.mp3
	rm -f output/progress.json

## Clean everything including BGM cache (forces BGM resynthesis next run)
clean-all: clean
	rm -f output/bgm_ambient.wav

## Show all videos in output/ with file sizes
list-videos:
	ls -lh output/short_*.mp4 2>/dev/null || echo "No videos found in output/"

## Show current .env configuration (masked for security)
config:
	@echo "── .env contents (keys masked) ──"
	@grep -v '^\s*#' .env | grep -v '^\s*$$' | sed 's/=.*/=***/'

## Check that all required API keys are set
check-keys:
	@$(PYTHON) -c "\
import os; from dotenv import load_dotenv; load_dotenv(); \
keys = {'GROQ_API_KEY': os.getenv('GROQ_API_KEY'), 'PEXELS_API_KEY': os.getenv('PEXELS_API_KEY'), 'ELEVENLABS_API_KEY': os.getenv('ELEVENLABS_API_KEY')}; \
[print(f'  ✅ {k}' if v else f'  ❌ {k} MISSING') for k, v in keys.items()]"

## Print this help message
help:
	@echo ""
	@echo "  YouTube Agent — Available Commands"
	@echo "  ════════════════════════════════════════════"
	@grep -E '^##' Makefile | sed 's/## /  /'
	@echo ""

.PHONY: install pip run topic video mvp dashboard serve scheduler analytics \
        trends optimize upload clean clean-all list-videos config check-keys help

