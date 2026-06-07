import os
import json
import logging
from groq import Groq

logger = logging.getLogger(__name__)

EDITOR_PROMPT = """You are an elite, award-winning YouTube Shorts Editor.
Your job is to transform a basic script and scene list into a highly engaging Edit Decision List (EDL).

You must map out:
1. The Voice SSML (add emotion, pitch, rate, and pauses).
2. The Visual pacing and speed ramps.
3. Transitions between scenes.
4. Motion Graphics (popups, counters, arrows).

INPUT SCRIPT:
{script}

INPUT SCENES:
{scenes}

---
VOICE ENGINE RULES (SSML):
Use <prosody> and <break> tags.
- For curiosity: <prosody rate="slow" pitch="-1st">
- For shock: <prosody rate="fast" pitch="+2st" volume="loud">
- For dramatic reveal: add <break time="0.5s"/> before the reveal.
- For question: <prosody pitch="+1st">

SPEED RAMP ENGINE RULES:
Assign a speed multiplier to each scene.
- Normal: 1.0
- Exciting: 1.2 or 1.5
- Reveal: 0.8 (slow motion)
NEVER keep the same pacing for the whole video.

TRANSITION ENGINE RULES:
Assign a transition to the END of each scene (to transition to the next).
Allowed transitions: "cut", "punch_zoom", "whip_pan", "flash", "glitch"
- Use "cut" for fast information scenes.
- Use "punch_zoom" for emphasis.
- Use "whip_pan" for quick changes in topic.
- Use "flash" for shocking reveals.
- Use "glitch" for tech/AI topics.

MOTION GRAPHICS ENGINE RULES:
Add an overlay every 4-5 seconds.
Allowed overlays: "none", "progress_bar", "number_counter", "stat_popup", "arrow", "highlight_box".

TIMING TARGETS:
Assign a "scene_type" to each scene:
- "hook" (0.5-1.2s target)
- "high_energy" (0.8-1.5s target)
- "information" (1.5-2.5s target)
- "reveal" (0.8-1.2s target)

OUTPUT EXACTLY THIS JSON FORMAT:
{
    "ssml_script": "<speak>The enriched script with SSML tags...</speak>",
    "edl": [
        {
            "scene_id": 0,
            "scene_type": "hook",
            "speed_ramp": 1.2,
            "transition": "punch_zoom",
            "motion_graphic": "none"
        },
        ...
    ]
}
"""

def generate_edl(script: str, scenes: list) -> dict:
    logger.info("[EditorAgent] Analyzing script and scenes to generate EDL...")
    client = Groq(api_key=os.environ.get("GROQ_API_KEY"))
    
    prompt = EDITOR_PROMPT.format(
        script=script,
        scenes=json.dumps(scenes, indent=2)
    )

    for attempt in range(3):
        try:
            res = client.chat.completions.create(
                messages=[{"role": "user", "content": prompt}],
                model="llama-3.1-8b-instant",
                temperature=0.7,
                response_format={"type": "json_object"}
            )
            raw = res.choices[0].message.content.strip()
            edl_data = json.loads(raw)
            
            # Validation
            if "ssml_script" not in edl_data or "edl" not in edl_data:
                raise ValueError("Missing required keys in EDL output")
            
            if len(edl_data["edl"]) != len(scenes):
                logger.warning(f"EDL length ({len(edl_data['edl'])}) mismatch with scenes ({len(scenes)})")
                # Fix length mismatch by padding or truncating
                while len(edl_data["edl"]) < len(scenes):
                    edl_data["edl"].append({
                        "scene_id": len(edl_data["edl"]),
                        "scene_type": "information",
                        "speed_ramp": 1.0,
                        "transition": "cut",
                        "motion_graphic": "none"
                    })
                edl_data["edl"] = edl_data["edl"][:len(scenes)]
                
            logger.info("[EditorAgent] ✅ EDL generated successfully.")
            return edl_data
            
        except Exception as e:
            logger.warning(f"[EditorAgent] Attempt {attempt+1} failed: {e}")
            import time
            time.sleep(2)
            
    # Fallback EDL
    logger.error("[EditorAgent] Failed to generate EDL, returning fallback.")
    fallback_edl = []
    for i in range(len(scenes)):
        fallback_edl.append({
            "scene_id": i,
            "scene_type": "information" if i > 0 else "hook",
            "speed_ramp": 1.0,
            "transition": "cut",
            "motion_graphic": "none"
        })
    return {
        "ssml_script": f"<speak>{script}</speak>",
        "edl": fallback_edl
    }
