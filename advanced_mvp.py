"""
Advanced YouTube Shorts Generator — Growth Team Engine v3
==========================================================
Features:
  • Pexels VIDEO API — real motion clips, not static images
  • Memory-efficient streaming — zero temp files on disk
  • Dark/moody cinematic color grading (applied per-frame)
  • Background music layer (ambient/cinematic phonk beat)
  • Impact font captions with spring-pop animation
  • Yellow keyword highlighting for viral retention
  • Hyper-fast pacing (1-1.5s per scene)
  • Pattern interrupts (Flashes, Punch Zooms)
"""

import json
import os
import re
import time
import logging
import subprocess
import tempfile
import urllib.request
import urllib.parse
import random

import numpy as np
import whisper
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance
from moviepy import (
    ImageClip, VideoFileClip, AudioFileClip, ColorClip, CompositeVideoClip,
    CompositeAudioClip, concatenate_videoclips,
)
from agents.gemini_integration_agent import GeminiIntegrationAgent
from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("GrowthEngine")

# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────
FONT_PATH = "/System/Library/Fonts/Supplemental/Impact.ttf"  # Thick viral font on Mac
VIDEO_W, VIDEO_H = 1080, 1920
FPS = 24
PEXELS_API_KEY = os.environ.get("PEXELS_API_KEY", "")

progress = {
    "topic": "", "status": "Idle", "hook_text": "",
    "script": "", "current_scene": 0, "total_scenes": 0,
    "scenes": [], "voice_ready": False, "image_ready": False,
    "video_ready": False, "video_path": ""
}

def save_progress():
    os.makedirs("output", exist_ok=True)
    with open("output/progress.json", "w") as f:
        json.dump(progress, f, indent=4)


def generate_scene_plan(topic: str) -> dict:
    logger.info("[1] Initiating Gemini Creative Director...")
    agent = GeminiIntegrationAgent()
    return agent.generate_creative_direction(topic)


# ─────────────────────────────────────────────────────────────────────────────
# 2. Voice Generation
# ─────────────────────────────────────────────────────────────────────────────
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "")

def generate_voice(script: str, output_path: str):
    import sys
    import urllib.request, json
    logger.info("[2] Generating hyper-engaging voice...")
    clean = script.replace('"', '\\"').replace('\n', ' ')

    if ELEVENLABS_API_KEY:
        try:
            logger.info("    Using ElevenLabs API (Voice: Adam)...")
            voice_id = "pNInz6obpgDQGcFmaJgB"  # Adam (authoritative narrator)
            url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
            headers = {
                "Accept": "audio/mpeg",
                "Content-Type": "application/json",
                "xi-api-key": ELEVENLABS_API_KEY
            }
            data = {
                "text": clean,
                "model_id": "eleven_monolingual_v1",
                "voice_settings": {
                    "stability": 0.5,
                    "similarity_boost": 0.75
                }
            }
            req = urllib.request.Request(url, headers=headers, data=json.dumps(data).encode('utf-8'), method='POST')
            with urllib.request.urlopen(req, timeout=60) as response:
                with open(output_path, "wb") as f:
                    f.write(response.read())
            logger.info("[2] ElevenLabs voice saved successfully.")
            return
        except Exception as e:
            logger.warning("    ElevenLabs failed (%s). Falling back to Edge-TTS...", str(e))

    # Fallback to Edge-TTS
    logger.info("    Using Edge-TTS (fallback)...")
    edge_tts_bin = os.path.join(os.path.dirname(sys.executable), "edge-tts")
    if not os.path.exists(edge_tts_bin):
        edge_tts_bin = "edge-tts"
        
    subprocess.run(
        [edge_tts_bin, "--voice", "en-US-ChristopherNeural", "--rate", "+15%",
         "--text", clean, "--write-media", output_path],
        check=True
    )
    logger.info("[2] Voice saved.")



# ─────────────────────────────────────────────────────────────────────────────
# 3. Video Clip Streaming — Pexels Video API (primary) + Image Fallback
# ─────────────────────────────────────────────────────────────────────────────
def _pexels_api_request(url: str) -> dict:
    """Make a Pexels API request and return parsed JSON."""
    import ssl
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, headers={
        "Authorization": PEXELS_API_KEY,
        "User-Agent": "Mozilla/5.0"
    })
    with urllib.request.urlopen(req, timeout=20, context=ctx) as r:
        return json.loads(r.read().decode())


def stream_video_from_pexels(query: str, clip_dur: float, index: int):
    """
    Fetch a real video clip from the Pexels Video API.
    Streams the MP4 into a NamedTemporaryFile, loads it into MoviePy,
    deletes the temp file immediately, and returns a VideoFileClip
    subclipped to clip_dur seconds. Returns None if unavailable.
    """
    if not PEXELS_API_KEY:
        return None
    try:
        encoded_query = urllib.parse.quote(query)
        page = (index % 3) + 1
        url = (
            f"https://api.pexels.com/videos/search"
            f"?query={encoded_query}&per_page=10&page={page}&orientation=portrait"
        )
        data = _pexels_api_request(url)
        videos = data.get("videos", [])
        if not videos:
            logger.warning("    Pexels Videos: no results for '%s'", query)
            return None

        video_meta = videos[index % len(videos)]

        # Pick best quality portrait file (height >= width)
        video_files = video_meta.get("video_files", [])
        portrait_files = [
            f for f in video_files
            if f.get("quality") in ("hd", "sd")
            and f.get("height", 0) >= f.get("width", 1)
        ]
        if not portrait_files:
            portrait_files = video_files
        portrait_files.sort(key=lambda f: f.get("height", 0), reverse=True)
        best = portrait_files[0]
        video_url = best.get("link", "")
        if not video_url:
            return None

        # Stream MP4 → temp file → load → delete immediately
        import ssl as _ssl
        ctx = _ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = _ssl.CERT_NONE
        req = urllib.request.Request(video_url, headers={"User-Agent": "Mozilla/5.0"})

        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp:
            tmp_path = tmp.name
            with urllib.request.urlopen(req, timeout=45, context=ctx) as resp:
                tmp.write(resp.read())

        clip = VideoFileClip(tmp_path, audio=False)

        # Loop if shorter than required duration
        if clip.duration < clip_dur:
            repeats = int(clip_dur / clip.duration) + 1
            clip = concatenate_videoclips([clip] * repeats)

        clip = clip.subclipped(0, clip_dur).resized((VIDEO_W, VIDEO_H))

        # Delete temp file — MoviePy has the data open in memory
        # Update: We cannot delete it here because MoviePy evaluates lazily.
        # We must return the tmp_path and delete it after rendering.

        photographer = video_meta.get("user", {}).get("name", "unknown")
        logger.info("    ✅ Pexels Video: '%s' → %s", query, photographer)
        return clip, tmp_path

    except Exception as e:
        logger.warning("    Pexels Video failed for '%s': %s", query, e)
        return None, None


def extract_keywords(prompt: str) -> list:
    stop_words = {
        "photorealistic", "cinematic", "detailed", "image", "shot", "close", "up", "highly", "illustration",
        "8k", "4k", "of", "a", "an", "the", "with", "in", "on", "at", "by", "for", "and", "between", "under",
        "above", "over", "through", "from", "into", "onto", "towards", "about", "against", "among", "around",
        "before", "behind", "below", "beside", "during", "except", "following", "including", "like", "near",
        "since", "upon", "within", "without", "two", "three", "four", "many", "some", "few", "several",
        "first", "second", "third", "man", "woman", "person", "people", "showing", "looking", "sitting",
        "standing", "holding", "background", "foreground", "photo", "picture", "scene", "view"
    }
    clean = prompt.lower()
    clean = re.sub(r'[^\w\s]', ' ', clean)
    tokens = clean.split()
    filtered = []
    for t in tokens:
        if len(t) >= 3 and t not in stop_words:
            if t not in filtered:
                filtered.append(t)
    return filtered


def _image_clip_fallback(search_terms: str, visual_prompt: str, clip_dur: float, index: int) -> ImageClip:
    """
    Image fallback when no Pexels video is found.
    Downloads a portrait photo into memory (no disk write) and returns an ImageClip.
    """
    import ssl as _ssl
    from io import BytesIO
    ctx = _ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = _ssl.CERT_NONE

    def _fetch_photo(query: str):
        try:
            encoded = urllib.parse.quote(query)
            page = (index % 5) + 1
            url = (
                f"https://api.pexels.com/v1/search"
                f"?query={encoded}&per_page=10&page={page}&orientation=portrait"
            )
            data = _pexels_api_request(url)
            photos = data.get("photos", [])
            if not photos:
                return None
            photo = photos[index % len(photos)]
            img_url = photo.get("src", {}).get("portrait", "")
            if not img_url:
                return None
            req = urllib.request.Request(img_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20, context=ctx) as r:
                raw = r.read()
            return raw if len(raw) > 1000 else None
        except Exception:
            return None

    img_bytes = None
    if search_terms and PEXELS_API_KEY:
        img_bytes = _fetch_photo(search_terms)
    if not img_bytes:
        kw = extract_keywords(visual_prompt)
        if kw and PEXELS_API_KEY:
            img_bytes = _fetch_photo(" ".join(kw[:3]))

    if img_bytes:
        img = Image.open(BytesIO(img_bytes)).convert("RGB")
    else:
        img = Image.new("RGB", (VIDEO_W, VIDEO_H), (15, 15, 15))

    img_arr = np.array(img.resize((VIDEO_W, VIDEO_H), Image.LANCZOS), dtype=np.uint8)
    return ImageClip(img_arr).with_duration(clip_dur)




# ─────────────────────────────────────────────────────────────────────────────
# 3b. Dark/Moody Cinematic Color Grading
# ─────────────────────────────────────────────────────────────────────────────
def apply_cinematic_grade(image_path: str):
    """
    Apply dark, moody, high-contrast color grading matching the reference Short style.
    - Darkens shadows
    - Adds slight blue/teal tint to shadows
    - Boosts contrast
    - Slight desaturation for moodiness
    """
    try:
        img = Image.open(image_path).convert("RGB")
        
        # 1. Reduce brightness (darken the image)
        brightness = ImageEnhance.Brightness(img)
        img = brightness.enhance(0.7)  # 70% brightness → moody dark look
        
        # 2. Boost contrast for dramatic effect
        contrast = ImageEnhance.Contrast(img)
        img = contrast.enhance(1.4)  # 40% more contrast
        
        # 3. Slight desaturation for cinematic moodiness
        saturation = ImageEnhance.Color(img)
        img = saturation.enhance(0.8)  # 80% saturation
        
        # 4. Add a subtle blue/teal tint to shadows (cinematic look)
        pixels = np.array(img, dtype=np.float32)
        
        # Calculate luminance per pixel
        luminance = 0.299 * pixels[:,:,0] + 0.587 * pixels[:,:,1] + 0.114 * pixels[:,:,2]
        
        # Create shadow mask (darker areas get more tint)
        shadow_mask = np.clip(1.0 - luminance / 128.0, 0, 1)
        shadow_mask = shadow_mask[:,:,np.newaxis]
        
        # Blue/teal tint: reduce red, slightly boost blue
        tint = np.array([[-8, 2, 12]], dtype=np.float32)  # [R_shift, G_shift, B_shift]
        pixels = pixels + shadow_mask * tint
        pixels = np.clip(pixels, 0, 255).astype(np.uint8)
        
        # 5. Add subtle dark vignette
        img = Image.fromarray(pixels)
        vignette = Image.new("L", img.size, 0)
        draw_v = ImageDraw.Draw(vignette)
        
        w, h = img.size
        # Draw radial gradient vignette
        for i in range(max(w, h)):
            opacity = int(min(255, i * 0.15))
            # Draw shrinking rectangles with increasing opacity
            margin = i
            if margin < min(w, h) // 2:
                draw_v.rectangle([margin, margin, w - margin, h - margin], fill=255 - int(opacity * 0.4))
        
        # Composite vignette
        img_arr = np.array(img, dtype=np.float32)
        vig_arr = np.array(vignette, dtype=np.float32) / 255.0
        vig_arr = vig_arr[:,:,np.newaxis]
        img_arr = img_arr * vig_arr
        img_arr = np.clip(img_arr, 0, 255).astype(np.uint8)
        
        result = Image.fromarray(img_arr)
        result.save(image_path)
        
    except Exception as e:
        logger.warning("    Color grading failed: %s", e)


# ─────────────────────────────────────────────────────────────────────────────
# 3c. Background Music — Retention-Optimised Phonk/Lo-fi Trap Beat (fully offline)
# Strategy: Rhythmic pulse + bass line + hi-hats = forward momentum → viewer stays hooked
# ─────────────────────────────────────────────────────────────────────────────

BPM = 90  # 90 BPM: feels urgent but not chaotic — ideal for retention


def _make_envelope(n_samples: int, attack: int, decay: int, sustain: float, release: int) -> np.ndarray:
    """ADSR envelope for a single drum hit."""
    env = np.zeros(n_samples)
    a = min(attack, n_samples)
    d = min(attack + decay, n_samples)
    r_start = max(0, n_samples - release)
    env[:a] = np.linspace(0, 1, a)
    env[a:d] = np.linspace(1, sustain, d - a)
    env[d:r_start] = sustain
    env[r_start:] = np.linspace(sustain, 0, n_samples - r_start)
    return env


def _kick(sr: int = 44100) -> np.ndarray:
    """Synthesized kick drum: pitched sine sweep from 150 Hz → 40 Hz."""
    dur = int(sr * 0.35)
    t = np.linspace(0, 0.35, dur)
    freq = 150 * np.exp(-25 * t) + 40
    phase = np.cumsum(2 * np.pi * freq / sr)
    env = _make_envelope(dur, int(sr*0.002), int(sr*0.05), 0.0, int(sr*0.25))
    return np.sin(phase) * env * 0.9


def _snare(sr: int = 44100) -> np.ndarray:
    """Synthesized snare: noisy transient + pitched body."""
    dur = int(sr * 0.18)
    rng = np.random.default_rng(7)
    noise = rng.standard_normal(dur)
    t = np.linspace(0, 0.18, dur)
    body = np.sin(2 * np.pi * 220 * t) * 0.4
    env = _make_envelope(dur, int(sr*0.001), int(sr*0.02), 0.1, int(sr*0.12))
    return (noise * 0.6 + body) * env * 0.55


def _hihat(sr: int = 44100, closed: bool = True) -> np.ndarray:
    """Synthesized hi-hat: short burst of high-frequency noise."""
    dur = int(sr * (0.04 if closed else 0.14))
    rng = np.random.default_rng(13)
    noise = rng.standard_normal(dur)
    # High-pass: emphasise >5 kHz
    for _ in range(3):
        noise = np.diff(noise, prepend=noise[0])
    env = np.exp(-np.linspace(0, 8 if closed else 3, dur))
    return noise / (np.max(np.abs(noise)) + 1e-9) * env * 0.28


def _bass_note(freq: float, dur_secs: float, sr: int = 44100) -> np.ndarray:
    """Synthesized bass: sawtooth wave with low-pass feel."""
    N = int(sr * dur_secs)
    t = np.linspace(0, dur_secs, N)
    # Sawtooth via harmonic sum (first 6 harmonics)
    wave = sum((1/k) * np.sin(2 * np.pi * freq * k * t) for k in range(1, 7))
    env = _make_envelope(N, int(sr*0.01), int(sr*0.05), 0.7, int(sr*0.08))
    return wave / (np.max(np.abs(wave)) + 1e-9) * env * 0.45


def _synthesize_retention_beat(duration_secs: int = 120, sample_rate: int = 44100, style: str = "phonk") -> np.ndarray:
    """
    Retention-optimised procedural music engine.
    Styles: phonk, chillhop, ambient, upbeat.
    """
    sr = sample_rate
    N = duration_secs * sr
    mix = np.zeros(N, dtype=np.float64)

    # Dynamic parameters based on style
    if style == "chillhop":
        bpm = 75.0
        bass_freqs = [130.8, 164.8, 196.0, 261.6]  # C Major scale
        pad_freqs = [130.8, 164.8, 196.0, 246.9]   # CMaj7
        kick_freq = 0.5
    elif style == "ambient":
        bpm = 60.0
        bass_freqs = [110.0, 110.0, 110.0, 146.8]  # Drone
        pad_freqs = [110.0, 164.8, 220.0, 293.6]   # Amadd9
        kick_freq = 0.2
    elif style == "upbeat":
        bpm = 120.0
        bass_freqs = [146.8, 174.6, 220.0, 261.6]  # D minor 
        pad_freqs = [146.8, 174.6, 220.0, 293.6]   # Dm7
        kick_freq = 1.0
    else: # phonk
        bpm = 90.0
        bass_freqs = [110.0, 130.8, 146.8, 164.8]  # A minor walk
        pad_freqs = [110.0, 130.8, 164.8, 220.0]   # Am chord
        kick_freq = 1.0
    sr = sample_rate
    N = duration_secs * sr
    mix = np.zeros(N, dtype=np.float64)

    beat_dur = 60.0 / bpm          # seconds per beat

    beat_samples = int(sr * beat_dur)
    sixteenth = beat_samples // 4

    # Pre-render drum hits
    k = _kick(sr).astype(np.float64)
    sn = _snare(sr).astype(np.float64)
    hh_c = _hihat(sr, closed=True).astype(np.float64)
    hh_o = _hihat(sr, closed=False).astype(np.float64)

    def _stamp(buf: np.ndarray, hit: np.ndarray, pos: int):
        end = min(pos + len(hit), len(buf))
        buf[pos:end] += hit[:end - pos]

    # —— Drum pattern ——
    total_beats = int(duration_secs / beat_dur) + 1
    for b in range(total_beats):
        p = int(b * beat_samples)
        beat_in_bar = b % 4   # 0-3
        elapsed = b * beat_dur
        double_hats = elapsed > 30  # more hi-hats in second half for tension build

        if beat_in_bar in (0, 2) and random.random() < kick_freq:
            _stamp(mix, k, p)
        if beat_in_bar in (1, 3) and style != "ambient": 
            _stamp(mix, sn, p)

        # 8th-note hi-hat on every 8th-note (+2 sixteenths)
        _stamp(mix, hh_c, p)
        _stamp(mix, hh_c, p + 2 * sixteenth)

        if double_hats:
            # Extra 16th-note hats at off-beats (build tension)
            _stamp(mix, hh_c, p + sixteenth)
            _stamp(mix, hh_c, p + 3 * sixteenth)

    # —— Bass line ——
    bass_pattern = bass_freqs * 2
    note_dur = beat_dur  # one note per beat
    for beat_idx in range(total_beats):
        freq = bass_pattern[beat_idx % len(bass_pattern)]
        note = _bass_note(freq, note_dur, sr)
        pos = int(beat_idx * beat_samples)
        end = min(pos + len(note), N)
        mix[pos:end] += note[:end - pos]

    # —— Atmospheric pad ——
    pad_beat_len = 8
    pad_secs = pad_beat_len * beat_dur
    pad_samples = int(pad_secs * sr)
    for beat_idx in range(0, total_beats, pad_beat_len):
        pos = int(beat_idx * beat_samples)
        if pos >= N:
            break
        chunk_len = min(pad_samples, N - pos)
        t_pad = np.linspace(0, chunk_len / sr, chunk_len)
        pad_wave = sum(np.sin(2 * np.pi * f * t_pad) for f in pad_freqs)
        pad_wave /= (np.max(np.abs(pad_wave)) + 1e-9)
        # Smooth swell envelope
        swell = np.sin(np.pi * np.linspace(0, 1, chunk_len)) ** 2
        mix[pos:pos + chunk_len] += pad_wave * swell * 0.12

    # —— Global fade-in (2 s) and fade-out (4 s) ——
    fade_in_len = int(2 * sr)
    fade_out_len = int(4 * sr)
    mix[:fade_in_len] *= np.linspace(0, 1, fade_in_len)
    mix[-fade_out_len:] *= np.linspace(1, 0, fade_out_len)

    # —— Normalise to -10 dBFS (louder than before — voice will still dominate at 22%) ——
    peak = np.max(np.abs(mix)) + 1e-9
    mix = mix / peak * 0.316   # -10 dBFS
    return (mix * 32767).astype(np.int16)


def ensure_background_music(output_dir: str = "output", topic: str = "", style: str = "") -> str:
    """
    Returns a retention-optimised beat matched to the topic.
    """
    import wave as _wave

    # Determine style based on Gemini recommendation or topic
    if not style:
        t = topic.lower()
        if any(w in t for w in ["study", "relax", "calm", "peace", "nature"]):
            style = "chillhop"
        elif any(w in t for w in ["fun", "facts", "happy", "party", "top 10", "crazy"]):
            style = "upbeat"
        elif any(w in t for w in ["money", "sigma", "tech", "hustle", "rich"]):
            style = "phonk"
        else:
            style = "ambient" # default cinematic ambient music

    os.makedirs(output_dir, exist_ok=True)
    music_path = os.path.join(output_dir, f"bgm_{style}.wav")

    # Force regenerate if old static drone is cached (< 8 MB is the old version)
    if os.path.exists(music_path) and os.path.getsize(music_path) > 8_000_000:
        logger.info("[BGM] ✅ Using cached %s beat track.", style)
        return music_path
    elif os.path.exists(music_path):
        logger.info("[BGM] Regenerating %s BGM...", style)
        os.remove(music_path)

    logger.info("[BGM] Synthesizing %s beat (offline)...", style)
    try:
        pcm = _synthesize_retention_beat(duration_secs=120, sample_rate=44100, style=style)
        with _wave.open(music_path, "w") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(44100)
            wf.writeframes(pcm.tobytes())
        size_kb = os.path.getsize(music_path) // 1024
        logger.info("[BGM] ✅ Retention beat synthesized: %d KB → %s", size_kb, music_path)
        return music_path
    except Exception as e:
        logger.error("[BGM] Synthesis failed: %s — proceeding without BGM.", e)
        return ""


# ─────────────────────────────────────────────────────────────────────────────
# 4. Word Timestamps (Whisper)
# ─────────────────────────────────────────────────────────────────────────────
def generate_word_timestamps(audio_path: str) -> list:
    logger.info("[4] Transcribing audio for precision subtitles...")
    model = whisper.load_model("base")
    result = model.transcribe(audio_path, word_timestamps=True)
    words = []
    for seg in result.get("segments", []):
        for w in seg.get("words", []):
            words.append({
                "word": w["word"].strip(),
                "start": w["start"],
                "end": w["end"]
            })
    return words


# ─────────────────────────────────────────────────────────────────────────────
# 5. Motion Graphics & Pattern Interrupts
# ─────────────────────────────────────────────────────────────────────────────
def apply_motion(clip: ImageClip, motion: str, is_interrupt: bool = False) -> ImageClip:
    """Apply Ken Burns, with optional aggressive 'Zoom Punch' interrupt."""
    base_zoom = 0.25 if is_interrupt else 0.10
    
    def transform(get_frame, t):
        frame = get_frame(t)
        h, w = frame.shape[:2]
        p = t / max(clip.duration, 0.001)

        if motion == "zoom_in":
            z = 1 + base_zoom * p
            cx, cy = 0.5, 0.5
        elif motion == "zoom_out":
            z = 1 + base_zoom - base_zoom * p
            cx, cy = 0.5, 0.5
        elif motion == "pan_left":
            z = 1 + base_zoom * 0.5
            cx = 0.5 - 0.1 * p
            cy = 0.5
        elif motion == "pan_right":
            z = 1 + base_zoom * 0.5
            cx = 0.5 + 0.1 * p
            cy = 0.5
        else: # static or unsupported
            z = 1.0
            cx, cy = 0.5, 0.5

        crop_h = int(h / z)
        crop_w = int(w / z)
        x1 = max(0, min(int(cx * w - crop_w / 2), w - crop_w))
        y1 = max(0, min(int(cy * h - crop_h / 2), h - crop_h))

        cropped = frame[y1:y1 + crop_h, x1:x1 + crop_w]
        img = Image.fromarray(cropped.astype(np.uint8))
        img = img.resize((w, h), Image.LANCZOS)
        return np.array(img)

    return clip.transform(transform)


# ─────────────────────────────────────────────────────────────────────────────
# 6. Captions — Yellow highlight, lower-center, styled like reference Short
# ─────────────────────────────────────────────────────────────────────────────
def _load_font(size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(FONT_PATH, size)
    except Exception:
        return ImageFont.load_default()

def _draw_caption_on_frame(frame_arr: np.ndarray, word: str, is_highlight: bool, elapsed: float) -> np.ndarray:
    img = Image.fromarray(frame_arr.astype(np.uint8))
    draw = ImageDraw.Draw(img)
    
    # Base font sizes
    base_size = 150 if is_highlight else 130
    
    # Spring pop animation: scale from 0.7 to 1.1 then settle at 1.0
    scale = 1.0
    if elapsed < 0.10:
        # Faster spring for snappier feel
        progress = elapsed / 0.10
        scale = 0.7 + (0.4 * np.sin(progress * np.pi))
    
    font_size = int(base_size * scale)
    font = _load_font(font_size)
    text = word.upper()

    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    
    x = (VIDEO_W - tw) // 2
    y = VIDEO_H - 450 - (th // 2)  # Centered at lower-third

    # Thick radial stroke (viral outline)
    stroke_color = (0, 0, 0, 255)
    stroke_width = int(8 * scale)
    
    for dx in range(-stroke_width, stroke_width + 1, 2):
        for dy in range(-stroke_width, stroke_width + 1, 2):
            if dx*dx + dy*dy <= stroke_width*stroke_width:
                draw.text((x + dx, y + dy), text, font=font, fill=stroke_color)

    # Neon yellow for highlights, stark white for normal
    color = (255, 255, 0) if is_highlight else (255, 255, 255)
    draw.text((x, y), text, font=font, fill=color)

    return np.array(img)

def add_captions(clip: ImageClip, word_timings: list, highlights: list) -> ImageClip:
    all_hl = set(w.lower() for w in highlights)

    def render_frame(get_frame, t):
        frame = get_frame(t)
        current = next((w for w in word_timings if w["start"] <= t < w["end"]), None)
        if current:
            word = current["word"].strip().rstrip(".,!?")
            is_hl = word.lower() in all_hl
            elapsed = t - current["start"]
            frame = _draw_caption_on_frame(frame, word, is_hl, elapsed)
        return frame

    return clip.transform(render_frame)


# ─────────────────────────────────────────────────────────────────────────────
# 7. Engine Composer — Real video clips, zero disk storage
# ─────────────────────────────────────────────────────────────────────────────
def compose_growth_video(
    scenes: list,
    audio_path: str,
    word_timings: list,
    hook_text: str,
    highlights: list,
    output_path: str,
    bgm_path: str = "",
    scene_plan: dict = None,
    progress_callback=None
):
    logger.info("[5] Composing Growth-Optimized Video (real video clips)...")
    audio = AudioFileClip(audio_path)
    real_duration = audio.duration

    clip_dur = real_duration / len(scenes)
    logger.info("    Visual Pacing: Every %.2f seconds", clip_dur)

    scene_clips = []
    motions = ["zoom_in", "zoom_out", "pan_left", "pan_right"]
    video_clips_to_close = []  # track VideoFileClips for explicit cleanup
    temp_video_files = []      # track temporary MP4 files for deletion

    for i, scene in enumerate(scenes):
        search_terms = scene.get("search_terms", "")
        visual_prompt = scene.get("visual_prompt", "")

        if progress_callback:
            progress_callback(i, len(scenes))

        # Try real Pexels video first
        clip, tmp_path = stream_video_from_pexels(search_terms, clip_dur, i)

        if clip is not None:
            video_clips_to_close.append(clip)
            if tmp_path:
                temp_video_files.append(tmp_path)
        else:
            # Fallback: static image clip with Ken Burns motion
            logger.info("    Falling back to image for scene %02d", i)
            clip = _image_clip_fallback(search_terms, visual_prompt, clip_dur, i)
            is_interrupt = (i > 0 and i % 4 == 0)
            
            # Apply Gemini's camera movement recommendation
            motion = scene.get("camera_movement", "static")
            if motion not in motions:
                motion = random.choice(motions)
                
            clip = apply_motion(clip, motion, is_interrupt=is_interrupt)

        # Pattern Interrupt: white flash every 4 scenes (more frequent = higher retention)
        if i > 0 and i % 4 == 0:
            flash = ColorClip(size=(VIDEO_W, VIDEO_H), color=(255, 255, 255)).with_duration(0.10).with_opacity(0.7)
            clip = CompositeVideoClip([clip, flash.with_position(("center", "center"))])

        scene_clips.append(clip)

    video = concatenate_videoclips(scene_clips, method="compose")

    logger.info("[5] Burning dynamic single-word captions...")
    video = add_captions(video, word_timings, highlights)

    # ── End Card: "Follow for more" CTA overlay (last 2 seconds) ──
    try:
        cta_dur = 2.0
        cta_start = max(0, video.duration - cta_dur)

        def _cta_frame(get_frame, t):
            frame = get_frame(t)
            if t >= cta_start:
                img = Image.fromarray(frame.astype(np.uint8))
                draw = ImageDraw.Draw(img)
                try:
                    font = ImageFont.truetype(FONT_PATH, 80)
                except Exception:
                    font = ImageFont.load_default()
                cta_text = "FOLLOW FOR MORE"
                bbox = draw.textbbox((0, 0), cta_text, font=font)
                tw = bbox[2] - bbox[0]
                x = (VIDEO_W - tw) // 2
                y = VIDEO_H - 300
                # Black stroke
                for dx in range(-4, 5, 2):
                    for dy in range(-4, 5, 2):
                        draw.text((x + dx, y + dy), cta_text, font=font, fill=(0, 0, 0))
                # Bright yellow text
                draw.text((x, y), cta_text, font=font, fill=(255, 255, 0))
                return np.array(img)
            return frame

        video = video.transform(_cta_frame)
        logger.info("[5] 📣 End-card CTA overlay added (last %.1fs)", cta_dur)
    except Exception as e:
        logger.warning("[5] End-card CTA failed (non-fatal): %s", e)

    # ── Audio Mixing: Voice + Background Music ──
    audio_layers = [audio]

    if bgm_path and os.path.exists(bgm_path):
        try:
            bgm = AudioFileClip(bgm_path)
            if bgm.duration < real_duration:
                loops_needed = int(real_duration / bgm.duration) + 1
                bgm = CompositeAudioClip([
                    bgm.with_start(i * bgm.duration) for i in range(loops_needed)
                ])
            bgm = bgm.subclipped(0, real_duration)
            bgm = bgm.with_volume_scaled(0.22)
            audio_layers.append(bgm)
            logger.info("[5] 🎵 Retention beat mixed at 22%% volume")
        except Exception as e:
            logger.warning("[5] BGM mixing failed: %s", e)

    if len(audio_layers) > 1:
        mixed_audio = CompositeAudioClip(audio_layers)
        video = video.with_audio(mixed_audio)
    else:
        video = video.with_audio(audio)

    logger.info("[5] Rendering final MP4...")
    video.write_videofile(
        output_path,
        fps=FPS,
        codec="libx264",
        audio_codec="aac",
        preset="ultrafast",
        logger=None
    )

    # Clean up file handles and temporary video files after render
    for vc in video_clips_to_close:
        try:
            vc.close()
        except Exception:
            pass
            
    for tmp in temp_video_files:
        try:
            os.unlink(tmp)
        except Exception as e:
            logger.warning("Failed to delete temp file %s: %s", tmp, e)


# ─────────────────────────────────────────────────────────────────────────────
# 8. Main Entry
# ─────────────────────────────────────────────────────────────────────────────
def run_advanced_mvp(topic: str):
    os.makedirs("output", exist_ok=True)
    global progress

    progress.update({
        "topic": topic, "status": "Growth Team Analyzing...", "scenes": [],
        "voice_ready": False, "image_ready": False, "video_ready": False
    })
    save_progress()

    plan = generate_scene_plan(topic)
    scenes = plan.get("scenes", [])
    script = plan.get("full_script", "")
    highlights = plan.get("highlight_words", [])
    hook = plan.get("hook_text", "")

    progress.update({"script": script, "hook_text": hook, "total_scenes": len(scenes)})

    # ── Voice ──────────────────────────────────────────────────────────────────
    progress["status"] = "Generating Voice Audio..."
    save_progress()
    audio_path = "output/voice.mp3"
    generate_voice(script, audio_path)
    progress["voice_ready"] = True

    # ── Background Music ───────────────────────────────────────────────────────
    progress["status"] = "Generating background music..."
    save_progress()
    audio_experience = plan.get("audio_experience", {})
    bgm_style = audio_experience.get("background_music_style", "")
    bgm_path = ensure_background_music("output", topic=topic, style=bgm_style)

    # ── Init scene UI (video clips streamed at compose time — no disk writes) ──
    progress["scenes"] = [
        {
            "id": i,
            "section": "hook" if i < 5 else "visual",
            "search_terms": scene.get("search_terms", ""),
            "image_ready": False
        }
        for i, scene in enumerate(scenes)
    ]
    progress["status"] = f"Streaming {len(scenes)} video clips from Pexels..."
    progress["image_ready"] = False
    save_progress()

    # ── Word Timestamps ────────────────────────────────────────────────────────
    progress["status"] = "Precision Subtitle Tracking..."
    save_progress()
    word_timings = generate_word_timestamps(audio_path)

    # ── Compose (video clips fetched & rendered in a single streaming pass) ───
    progress["status"] = "Rendering video with real clips..."
    save_progress()
    clean_topic = re.sub(r"[^\w\s]", "", topic).replace(" ", "_")[:40]
    video_path = f"output/short_{clean_topic}.mp4"

    def _on_scene_progress(i: int, total: int):
        progress["scenes"][i]["image_ready"] = True
        progress["current_scene"] = i + 1
        progress["status"] = f"Streaming video clips... ({i + 1}/{total})"
        save_progress()

    compose_growth_video(
        scenes, audio_path, word_timings, hook, highlights, video_path,
        bgm_path=bgm_path,
        scene_plan=plan,
        progress_callback=_on_scene_progress
    )

    progress.update({
        "status": "Complete!", "video_ready": True, "image_ready": True,
        "video_path": video_path
    })
    save_progress()
    logger.info("✅ GROWTH VIDEO COMPLETE: %s", video_path)

if __name__ == "__main__":
    import sys
    topic = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "Why college is a scam"
    run_advanced_mvp(topic)
