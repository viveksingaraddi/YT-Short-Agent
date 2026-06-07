from fastapi import FastAPI, BackgroundTasks
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
import json, os, subprocess, sys

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

os.makedirs("output", exist_ok=True)
os.makedirs("output/scenes", exist_ok=True)
app.mount("/output", StaticFiles(directory="output"), name="output")

_pipeline_running = False

def _run_pipeline(topic: str | None):
    global _pipeline_running
    _pipeline_running = True
    cmd = [sys.executable, "run.py"]
    if topic:
        cmd += ["--topic", topic]
    subprocess.run(cmd, cwd=os.getcwd())
    _pipeline_running = False

@app.get("/", response_class=HTMLResponse)
async def read_root():
    with open("templates/index.html", "r") as f:
        return f.read()

@app.get("/api/progress")
async def get_progress():
    try:
        if os.path.exists("output/progress.json"):
            with open("output/progress.json", "r") as f:
                return json.load(f)
        return {"status": "Idle", "topic": "", "script": "", "voice_ready": False,
                "image_ready": False, "video_ready": False, "scenes": [], "pipeline_running": False}
    except Exception as e:
        return {"error": str(e)}

@app.post("/api/run")
async def trigger_run(background_tasks: BackgroundTasks, topic: str = ""):
    global _pipeline_running
    if _pipeline_running:
        return {"status": "already_running", "message": "Pipeline is already running."}
    background_tasks.add_task(_run_pipeline, topic or None)
    return {"status": "started", "message": f"Pipeline started for topic: {topic or 'auto'}"}

@app.post("/api/upload")
async def trigger_upload(background_tasks: BackgroundTasks):
    def _do_upload():
        script = """
from agents.youtube_upload_agent import run_upload_agent
import glob, os, json
videos = sorted(glob.glob('output/short_*.mp4'), key=os.path.getmtime, reverse=True)
if videos:
    video_path = videos[0]
    print('Uploading:', video_path)
    
    # Try to load topic from progress.json
    topic = "Auto Upload"
    if os.path.exists('output/progress.json'):
        with open('output/progress.json', 'r') as f:
            data = json.load(f)
            topic = data.get('topic', topic)
            
    run_upload_agent(video_path=video_path, topic=topic, script='', hook_text='', privacy='private')
"""
        subprocess.run([sys.executable, "-c", script], cwd=os.getcwd())

    background_tasks.add_task(_do_upload)
    return {"status": "started", "message": "Upload started in background."}

@app.get("/api/status")
async def get_status():
    return {"pipeline_running": _pipeline_running}

@app.get("/api/analytics")
async def get_analytics():
    import sqlite3
    db_path = "data/youtube_factory.db"
    if not os.path.exists(db_path):
        return {"data": []}
    
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        
        # Get the latest analytics for each video
        cursor = conn.execute("""
            SELECT u.video_id, u.title, u.uploaded_at, a.views, a.likes, a.comments, a.avg_view_duration
            FROM uploads u
            LEFT JOIN analytics a ON u.video_id = a.video_id
            WHERE u.status IN ('uploaded', 'uploaded_no_thumb')
              AND (a.id IN (SELECT MAX(id) FROM analytics GROUP BY video_id) OR a.id IS NULL)
            ORDER BY u.uploaded_at DESC
        """)
        rows = cursor.fetchall()
        conn.close()
        
        return {"data": [dict(row) for row in rows]}
    except Exception as e:
        return {"error": str(e)}

@app.delete("/api/logs/{video_id}")
async def delete_log(video_id: str):
    import sqlite3
    db_path = "data/youtube_factory.db"
    try:
        conn = sqlite3.connect(db_path)
        conn.execute("DELETE FROM uploads WHERE video_id = ?", (video_id,))
        conn.execute("DELETE FROM analytics WHERE video_id = ?", (video_id,))
        conn.commit()
        conn.close()
        return {"status": "success"}
    except Exception as e:
        return {"error": str(e)}
