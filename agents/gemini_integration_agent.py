import os
import json
import logging
import re
import time
from typing import Dict, Any

from google import genai
from google.genai import types
from groq import Groq
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("GeminiCreativeDirector")

# ─────────────────────────────────────────────────────────────────────────────
# Prompt Engineering
# ─────────────────────────────────────────────────────────────────────────────
GEMINI_CREATIVE_DIRECTOR_PROMPT = '''You are the elite Creative Director for a YouTube Shorts growth team.
Your ONLY KPIs: Watch-Through Rate, Average View Duration, and Subscriber Conversion.

TOPIC: "{topic}"

STEP 1: SCRIPT & HOOK
- Hook (Seconds 0-3): Specific, falsifiable claim or shocking statistic.
- Script structure: Open loops every 3-4 sentences. Fast pacing. 
- Length: Exactly 140 to 160 words (for a 50-55s Short).
- Ending: Natural CTA woven into the narration.

STEP 2: STORYBOARD & VISUAL DECISIONS
- Break the script into EXACTLY 15 scenes.
- For each scene, you must decide the `visual_type`:
  - "stock_footage": Best for real-world scenarios, people, nature, objects.
  - "ai_video": Best for surreal, futuristic, historical, or impossible scenarios.
  - "motion_graphics": Best for data, lists, or conceptual text.
  - "screenshot": Best for news articles, tweets, or evidence.
  - "infographic": Best for charts and statistics.
- Provide a `visual_prompt` (cinematic description) and `search_terms` (for stock fetching).
- Provide `camera_movement`, `transition`, and `sound_effect` recommendations.
- Score each scene (1-100) based on predicted viewer retention.

STEP 3: AUDIO & RETENTION ANALYSIS
- Recommend a background music style.
- Predict viewer drop-off points and suggest retention optimizations.

Return ONLY valid JSON matching this structure:
{
  "hook_text": "SHORT SPECIFIC HOOK (max 5 words, ALL CAPS)",
  "full_script": "The 140-160 word narration.",
  "scenes": [
    {
      "visual_type": "stock_footage|ai_video|motion_graphics|screenshot|infographic",
      "visual_prompt": "Photorealistic image of...",
      "search_terms": "specific search term",
      "camera_movement": "zoom_in|zoom_out|pan_left|pan_right|static",
      "transition": "cut|flash|fade|glitch",
      "motion_graphics_overlay": "Optional text/graphics overlay",
      "sound_effect": "whoosh|boom|riser|glitch|none",
      "b_roll_suggestion": "Alternative cutaway shot",
      "scene_score": 90,
      "drop_off_risk": "low|medium|high"
    }
  ],
  "highlight_words": ["word1", "word2", "word3", "word4", "word5", "word6", "word7", "word8"],
  "audio_experience": {
    "background_music_style": "phonk|ambient|chillhop|upbeat",
    "sound_effect_timeline": ["0:03 - Boom", "0:15 - Riser"]
  },
  "retention_analysis": {
    "predicted_drop_off_points": ["0:08", "0:30"],
    "optimization_suggestions": ["Speed up transition", "Add pattern break"],
    "overall_score": 92
  }
}
'''

# ─────────────────────────────────────────────────────────────────────────────
# Groq Fallback Engine
# ─────────────────────────────────────────────────────────────────────────────
def _fallback_to_groq(topic: str) -> Dict[str, Any]:
    """Fallback to the Groq Llama 3 API if Gemini is unavailable."""
    logger.warning("Gemini API failed or unavailable. Falling back to Groq (Llama 3.1).")
    client = Groq(api_key=os.environ.get("GROQ_API_KEY"))
    prompt = GEMINI_CREATIVE_DIRECTOR_PROMPT.replace("{topic}", topic)
    
    for attempt in range(3):
        try:
            res = client.chat.completions.create(
                messages=[{"role": "user", "content": prompt}],
                model="llama-3.1-8b-instant",
                temperature=0.8,
                response_format={"type": "json_object"}
            )
            raw = res.choices[0].message.content.strip()
            raw = re.sub(r"^```[a-z]*\n?", "", raw)
            raw = re.sub(r"\n?```$", "", raw)
            plan = json.loads(raw)
            
            scenes = plan.get("scenes", [])
            if len(scenes) < 10:
                raise ValueError("Too few scenes")
                
            return plan
        except Exception as e:
            logger.warning("Groq attempt %d failed: %s", attempt + 1, e)
            time.sleep(2)
            
    return _absolute_fallback_plan(topic)

# ─────────────────────────────────────────────────────────────────────────────
# Core Agent Logic
# ─────────────────────────────────────────────────────────────────────────────
class GeminiIntegrationAgent:
    def __init__(self):
        self.api_key = os.environ.get("GEMINI_API_KEY")
        if self.api_key:
            self.client = genai.Client(api_key=self.api_key)
        else:
            self.client = None
            logger.warning("GEMINI_API_KEY not found. Agent will use Groq fallback.")

    def generate_creative_direction(self, topic: str) -> Dict[str, Any]:
        """Orchestrates script analysis, storyboarding, and retention optimization."""
        logger.info("[Gemini] Analyzing topic and generating creative direction: '%s'", topic)
        
        if not self.client:
            return _fallback_to_groq(topic)
            
        prompt = GEMINI_CREATIVE_DIRECTOR_PROMPT.replace("{topic}", topic)
        
        # We will use Gemini 2.0 Flash as it is fast and excellent at structured outputs
        for attempt in range(3):
            try:
                response = self.client.models.generate_content(
                    model='gemini-2.0-flash',
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.7,
                    ),
                )
                
                raw = response.text.strip()
                plan = json.loads(raw)
                
                # Validation & Refining Phase
                plan = self.score_and_refine(plan)
                
                logger.info("[Gemini] Scene plan generated successfully.")
                logger.info("[Gemini] Overall Retention Score: %s", plan.get("retention_analysis", {}).get("overall_score"))
                return plan
                
            except Exception as e:
                logger.warning("[Gemini] Attempt %d failed: %s", attempt + 1, e)
                time.sleep(2)
                
        return _fallback_to_groq(topic)

    def score_and_refine(self, plan: Dict[str, Any]) -> Dict[str, Any]:
        """
        Evaluate the proposed storyboard. If a scene is weak (score < 70) 
        or generic, we could theoretically ask Gemini to regenerate it.
        For now, we enforce minimum scene counts and sanitize outputs.
        """
        scenes = plan.get("scenes", [])
        if len(scenes) < 10:
             raise ValueError(f"Too few scenes generated: {len(scenes)}")
             
        # Normalize fields
        for idx, scene in enumerate(scenes):
            if "visual_type" not in scene:
                scene["visual_type"] = "stock_footage"
            if "camera_movement" not in scene:
                scene["camera_movement"] = "static"
            if "transition" not in scene:
                scene["transition"] = "cut"
                
            score = scene.get("scene_score", 0)
            if score < 70:
                logger.debug(f"[Gemini] Warning: Scene {idx} has a low retention score ({score}).")
                # In a v2, we would ping Gemini again to fix this specific scene
                
        return plan

# ─────────────────────────────────────────────────────────────────────────────
# Absolute Fallback
# ─────────────────────────────────────────────────────────────────────────────
def _absolute_fallback_plan(topic: str) -> Dict[str, Any]:
    topic_words = topic.lower().split()
    return {
        "hook_text": f"{topic.upper()[:30]} EXPOSED",
        "full_script": f"Everything you know about {topic} is about to change. The truth has been hidden in plain sight. In the next 50 seconds, you'll learn what 99% of people will never know. The evidence is undeniable — and once you see it, you can't unsee it. Here's what they don't want you to know. The data speaks for itself. Follow for part 2, because this goes deeper than anyone realizes.",
        "scenes": [
            {
                "visual_type": "stock_footage",
                "visual_prompt": f"Dramatic portrait related to {topic}, cinematic 8k",
                "search_terms": " ".join(topic_words[:3]),
                "camera_movement": "zoom_in",
                "transition": "cut",
                "motion_graphics_overlay": "none",
                "sound_effect": "whoosh",
                "b_roll_suggestion": "close up shot",
                "scene_score": 85,
                "drop_off_risk": "low"
            }
            for _ in range(15)
        ],
        "highlight_words": ["truth", "hidden", "99%", "evidence", "undeniable", "secret", "exposed", "know"],
        "audio_experience": {
            "background_music_style": "phonk",
            "sound_effect_timeline": []
        },
        "retention_analysis": {
            "predicted_drop_off_points": [],
            "optimization_suggestions": [],
            "overall_score": 80
        }
    }
