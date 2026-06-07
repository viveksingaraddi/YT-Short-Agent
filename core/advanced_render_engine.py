import os
import random
import logging
import numpy as np
from moviepy.editor import VideoFileClip, CompositeVideoClip, ColorClip, TextClip, ImageClip
from moviepy.video.fx.all import speedx, resize, crop
import PIL
from PIL import Image, ImageDraw, ImageFilter, ImageFont

logger = logging.getLogger(__name__)

VIDEO_W, VIDEO_H = 1080, 1920

# ─────────────────────────────────────────────────────────────────────────────
# 1. Transitions
# ─────────────────────────────────────────────────────────────────────────────

def apply_transition(clip1: VideoFileClip, clip2: VideoFileClip, transition_type: str) -> CompositeVideoClip:
    """Applies a transition effect between the end of clip1 and the start of clip2."""
    if transition_type == "flash":
        flash = ColorClip(size=(VIDEO_W, VIDEO_H), color=(255, 255, 255)).with_duration(0.15).with_opacity(0.8)
        # Put flash over the start of clip2
        clip2 = CompositeVideoClip([clip2, flash.with_position(("center", "center"))])
        
    elif transition_type == "punch_zoom":
        # Scale up clip2 by 1.2x at the very beginning quickly
        def _zoom_in(t):
            scale = max(1.0, 1.3 - (t * 2)) # Zoom from 1.3 to 1.0 in 0.15s
            return scale
        clip2 = resize(clip2, _zoom_in)
        # Crop back to center
        clip2 = crop(clip2, x_center=VIDEO_W/2, y_center=VIDEO_H/2, width=VIDEO_W, height=VIDEO_H)

    elif transition_type == "glitch":
        # Simple RGB split glitch at start of clip2
        def _glitch_filter(get_frame, t):
            frame = get_frame(t)
            if t < 0.15:
                # shift red channel right, blue channel left
                shift = int(20 * (0.15 - t))
                r = frame[:, :, 0]
                g = frame[:, :, 1]
                b = frame[:, :, 2]
                r_shifted = np.roll(r, shift, axis=1)
                b_shifted = np.roll(b, -shift, axis=1)
                return np.stack([r_shifted, g, b_shifted], axis=-1)
            return frame
        clip2 = clip2.fl(_glitch_filter)

    # We just return clip2 modified for now. In a true NLE we'd crossfade or overlap,
    # but sequential concatenation handles these start-effects nicely.
    return clip2

# ─────────────────────────────────────────────────────────────────────────────
# 2. Speed Ramps
# ─────────────────────────────────────────────────────────────────────────────

def apply_speed_ramp(clip: VideoFileClip, speed_multiplier: float):
    """Applies speedup or slowdown."""
    if speed_multiplier == 1.0:
        return clip
    logger.info(f"    -> Applying speed ramp: {speed_multiplier}x")
    return speedx(clip, factor=speed_multiplier)

# ─────────────────────────────────────────────────────────────────────────────
# 3. Motion Graphics (Overlays)
# ─────────────────────────────────────────────────────────────────────────────

def _make_progress_bar(duration: float, width: int = 800, height: int = 15, color: tuple = (255, 215, 0)) -> VideoFileClip:
    """Creates an animated progress bar."""
    def _make_frame(t):
        progress = min(1.0, t / duration)
        current_width = max(1, int(width * progress))
        frame = np.zeros((height, width, 4), dtype=np.uint8)
        frame[:, :current_width] = list(color) + [255] # RGBA
        return frame
    
    # We use a trick: save frame to PIL and return RGBA array for clip
    # But MoviePy ColorClip or ImageClip is easier. Actually, VideoClip with frame function:
    from moviepy.editor import VideoClip
    clip = VideoClip(_make_frame, duration=duration, ismask=False)
    # Convert RGBA to RGB with mask
    def _rgb(t): return _make_frame(t)[:,:,:3]
    def _mask(t): return _make_frame(t)[:,:,3] / 255.0
    
    from moviepy.video.VideoClip import ImageClip
    # This is slightly complex in moviepy 1.x without true RGBA, but we'll use a solid color and crop it
    bar = ColorClip(size=(width, height), color=color).with_duration(duration)
    def _anim_crop(get_frame, t):
        f = get_frame(t)
        progress = min(1.0, t / duration)
        w = max(1, int(width * progress))
        # Black out the rest
        f[:, w:] = 0
        return f
    bar = bar.fl(_anim_crop)
    return bar

def add_motion_graphic(video: VideoFileClip, graphic_type: str, start_time: float, duration: float) -> CompositeVideoClip:
    if graphic_type == "progress_bar":
        logger.info("    -> Adding Progress Bar overlay")
        bar = _make_progress_bar(duration)
        bar = bar.with_position(("center", VIDEO_H - 150)).with_start(start_time)
        return CompositeVideoClip([video, bar])
        
    elif graphic_type == "stat_popup":
        logger.info("    -> Adding Stat Popup overlay")
        # Generates a quick text box
        stat_val = str(random.randint(40, 99)) + "%"
        txt = TextClip(stat_val, fontsize=100, color="white", bg_color="red", font="Impact", stroke_color="black", stroke_width=4)
        txt = txt.with_duration(min(duration, 1.5)).with_position(("center", "center")).with_start(start_time)
        
        # Pop in animation
        def _pop(t):
            if t < 0.2: return min(1.0, t * 5)
            return 1.0
        txt = resize(txt, _pop)
        return CompositeVideoClip([video, txt])
        
    return video
