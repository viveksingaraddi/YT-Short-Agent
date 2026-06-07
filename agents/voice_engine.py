import os
import sys
import re
import subprocess
import tempfile
import logging
from moviepy.editor import AudioFileClip, concatenate_audioclips
import numpy as np

logger = logging.getLogger(__name__)

def strip_ssml(text: str) -> str:
    """Removes all SSML tags for plain text reading."""
    return re.sub(r'<[^>]+>', '', text)

def _generate_silence(duration: float) -> AudioFileClip:
    """Generates a silent AudioFileClip of a specific duration."""
    # Create an empty audio array
    sr = 44100
    silent_arr = np.zeros(int(sr * duration))
    
    # Save to a temp wav file, then load as AudioFileClip
    import soundfile as sf
    tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    sf.write(tmp.name, silent_arr, sr)
    
    clip = AudioFileClip(tmp.name)
    return clip, tmp.name

def _run_edge_tts(text: str, rate: str, pitch: str, volume: str) -> AudioFileClip:
    """Runs Edge-TTS on a single chunk of text and returns the AudioFileClip."""
    edge_tts_bin = os.path.join(os.path.dirname(sys.executable), "edge-tts")
    if not os.path.exists(edge_tts_bin):
        edge_tts_bin = "edge-tts"
        
    tmp = tempfile.NamedTemporaryFile(suffix=".mp3", delete=False)
    tmp.close()
    
    cmd = [
        edge_tts_bin, 
        "--voice", "en-US-ChristopherNeural", 
        "--text", text, 
        "--write-media", tmp.name
    ]
    
    if rate:
        if rate == "slow": rate = "-15%"
        elif rate == "fast": rate = "+20%"
        elif not rate.endswith("%"): rate = "+0%"
        cmd.extend(["--rate", rate])
    else:
        cmd.extend(["--rate", "+10%"]) # Default pacing
        
    if pitch:
        if pitch == "high": pitch = "+10Hz"
        elif pitch == "low": pitch = "-10Hz"
        cmd.extend(["--pitch", pitch])
        
    if volume:
        cmd.extend(["--volume", volume])

    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    
    clip = AudioFileClip(tmp.name)
    return clip, tmp.name

def generate_directed_voice(ssml_text: str, output_path: str):
    """
    Parses SSML like:
    <speak>
      Are you <prosody rate="fast" pitch="+1st">ready</prosody> for this?
      <break time="1s"/>
      Let's go.
    </speak>
    And generates a continuous AudioFileClip with emotional dynamics.
    """
    logger.info("[VoiceEngine] Parsing SSML for dynamic voice direction...")
    
    # Strip <speak> tags
    content = re.sub(r'</?speak>', '', ssml_text)
    
    # Simple regex parser for <prosody> and <break>
    # It splits the text by tags, keeping the tags in the array
    tokens = re.split(r'(<[^>]+>)', content)
    
    audio_clips = []
    temp_files = []
    
    current_rate = None
    current_pitch = None
    current_volume = None
    
    for token in tokens:
        if not token.strip():
            continue
            
        if token.startswith("<prosody"):
            # Extract attributes
            rate_match = re.search(r'rate="([^"]+)"', token)
            pitch_match = re.search(r'pitch="([^"]+)"', token)
            vol_match = re.search(r'volume="([^"]+)"', token)
            
            if rate_match: current_rate = rate_match.group(1)
            if pitch_match: current_pitch = pitch_match.group(1)
            if vol_match: current_volume = vol_match.group(1)
            
        elif token.startswith("</prosody>"):
            current_rate = None
            current_pitch = None
            current_volume = None
            
        elif token.startswith("<break"):
            time_match = re.search(r'time="([^"]+)"', token)
            if time_match:
                duration_str = time_match.group(1).replace("s", "")
                try:
                    duration = float(duration_str)
                    logger.info(f"    -> Inserting {duration}s dramatic pause.")
                    clip, tmp_path = _generate_silence(duration)
                    audio_clips.append(clip)
                    temp_files.append(tmp_path)
                except ValueError:
                    pass
        else:
            # It's actual text
            text = token.strip()
            if text:
                logger.info(f"    -> Speaking: '{text[:30]}...' (Rate: {current_rate}, Pitch: {current_pitch})")
                clip, tmp_path = _run_edge_tts(text, current_rate, current_pitch, current_volume)
                audio_clips.append(clip)
                temp_files.append(tmp_path)
                
    if audio_clips:
        logger.info("[VoiceEngine] Concatenating directed voice segments...")
        final_audio = concatenate_audioclips(audio_clips)
        final_audio.write_audiofile(output_path, fps=44100, logger=None)
        
        # Cleanup clips
        for clip in audio_clips:
            clip.close()
            
    # Cleanup temp files
    for tmp in temp_files:
        try:
            os.unlink(tmp)
        except Exception:
            pass
            
    logger.info(f"[VoiceEngine] ✅ Dynamic voice saved to {output_path}")
