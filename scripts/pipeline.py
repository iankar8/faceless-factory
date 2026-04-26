#!/usr/bin/env python3
"""
Faceless Factory — Video Production Pipeline

Takes a script + metadata and produces a finished YouTube video:
  1. Generate images from prompts (Pollinations.ai — free)
  2. Synthesize voiceover (ElevenLabs API)
  3. Generate captions (Whisper)
  4. Assemble video (FFmpeg with Ken Burns effect)
  5. Upload to YouTube (YouTube Data API v3)

Usage:
  python pipeline.py --channel-dir ./channels/ancient-systems \
    --script-file output/script.json

The script.json should match the youtube-script-writer SKILL.md output format.
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
import urllib.parse
from pathlib import Path

# ── Config ──────────────────────────────────────────────────

ELEVENLABS_API_KEY = os.environ.get("ELEVENLABS_API_KEY", "")
POLLINATIONS_BASE = "https://image.pollinations.ai/prompt"
WHISPER_MODEL = "base"  # tiny, base, small, medium, large
OUTPUT_RESOLUTION = "1080x1920"  # 9:16 for Shorts, override for long-form
LONG_FORM_RESOLUTION = "1920x1080"  # 16:9


def log(msg: str):
    print(f"[pipeline] {msg}", file=sys.stderr)


# ── Step 1: Image Generation (Pollinations.ai — free) ──────

def generate_images(image_prompts: list[dict], output_dir: Path, image_style: str = "") -> list[Path]:
    """Generate images from prompts using Pollinations.ai (free, no API key)."""
    images = []
    img_dir = output_dir / "images"
    img_dir.mkdir(exist_ok=True)

    for i, prompt_data in enumerate(image_prompts):
        prompt = prompt_data["prompt"]
        if image_style:
            prompt = f"{prompt}, {image_style}"

        # Pollinations.ai: simple URL-based API
        encoded = urllib.parse.quote(prompt)
        url = f"{POLLINATIONS_BASE}/{encoded}?width=1920&height=1080&nologo=true"

        img_path = img_dir / f"frame_{i:03d}.jpg"

        if img_path.exists():
            log(f"  Image {i} already exists, skipping")
            images.append(img_path)
            continue

        log(f"  Generating image {i}/{len(image_prompts)}: {prompt[:60]}...")
        try:
            urllib.request.urlretrieve(url, str(img_path))
            images.append(img_path)
            time.sleep(2)  # polite delay between requests
        except Exception as e:
            log(f"  WARNING: Image {i} failed: {e}")
            # Create a blank placeholder
            subprocess.run([
                "ffmpeg", "-y", "-f", "lavfi", "-i",
                "color=c=black:s=1920x1080:d=1",
                "-frames:v", "1", str(img_path)
            ], capture_output=True)
            images.append(img_path)

    return images


# ── Step 2: Voice Synthesis (ElevenLabs) ────────────────────

def synthesize_voice(script_text: str, voice_id: str, output_dir: Path) -> Path:
    """Synthesize voiceover using ElevenLabs API."""
    audio_path = output_dir / "voiceover.mp3"

    if audio_path.exists():
        log("  Voiceover already exists, skipping")
        return audio_path

    if not ELEVENLABS_API_KEY:
        log("  WARNING: No ELEVENLABS_API_KEY set. Writing script to pending.")
        (output_dir / "pending_script.txt").write_text(script_text)
        raise RuntimeError("ElevenLabs API key not configured")

    # Default voice if none specified
    if not voice_id:
        voice_id = "pNInz6obpgDQGcFmaJgB"  # Adam — default male narrator

    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
    headers = {
        "xi-api-key": ELEVENLABS_API_KEY,
        "Content-Type": "application/json",
    }
    payload = json.dumps({
        "text": script_text,
        "model_id": "eleven_flash_v2_5",  # Flash model — 0.5x credits
        "voice_settings": {
            "stability": 0.5,
            "similarity_boost": 0.75,
            "style": 0.3,
        }
    }).encode()

    log(f"  Synthesizing voiceover ({len(script_text)} chars)...")
    req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
    with urllib.request.urlopen(req) as resp:
        audio_path.write_bytes(resp.read())

    log(f"  Voiceover saved: {audio_path}")
    return audio_path


# ── Step 3: Captions (Whisper) ──────────────────────────────

def generate_captions(audio_path: Path, output_dir: Path) -> Path:
    """Generate SRT captions from audio using Whisper."""
    srt_path = output_dir / "captions.srt"

    if srt_path.exists():
        log("  Captions already exist, skipping")
        return srt_path

    log("  Generating captions with Whisper...")
    try:
        result = subprocess.run([
            "whisper", str(audio_path),
            "--model", WHISPER_MODEL,
            "--output_format", "srt",
            "--output_dir", str(output_dir),
        ], capture_output=True, text=True, timeout=300)

        # Whisper outputs as voiceover.srt
        whisper_output = output_dir / "voiceover.srt"
        if whisper_output.exists():
            whisper_output.rename(srt_path)
        log(f"  Captions saved: {srt_path}")
    except FileNotFoundError:
        log("  WARNING: Whisper not installed. Skipping captions.")
        srt_path.write_text("")  # empty SRT
    except subprocess.TimeoutExpired:
        log("  WARNING: Whisper timed out. Skipping captions.")
        srt_path.write_text("")

    return srt_path


# ── Step 4: Video Assembly (FFmpeg) ─────────────────────────

def assemble_video(
    images: list[Path],
    audio_path: Path,
    captions_path: Path,
    output_dir: Path,
    format_type: str = "long-form",
) -> Path:
    """Assemble final video from images + audio + captions using FFmpeg."""
    video_path = output_dir / "final_video.mp4"

    if video_path.exists():
        log("  Video already exists, skipping")
        return video_path

    # Get audio duration
    probe = subprocess.run([
        "ffprobe", "-v", "quiet", "-show_entries", "format=duration",
        "-of", "csv=p=0", str(audio_path)
    ], capture_output=True, text=True)
    total_duration = float(probe.stdout.strip()) if probe.stdout.strip() else 60.0

    # Calculate duration per image
    duration_per_image = total_duration / len(images)

    resolution = LONG_FORM_RESOLUTION if format_type == "long-form" else OUTPUT_RESOLUTION

    # Build FFmpeg filter for Ken Burns (zoom/pan) effect on each image
    # Simple approach: concatenate images as a slideshow with crossfade
    inputs = []
    filter_parts = []

    for i, img in enumerate(images):
        inputs.extend(["-loop", "1", "-t", str(duration_per_image), "-i", str(img)])
        # Ken Burns: slow zoom in from 100% to 110%
        filter_parts.append(
            f"[{i}:v]scale=2160:-1,zoompan=z='min(zoom+0.0005,1.1)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={int(duration_per_image*25)}:s={resolution}:fps=25[v{i}]"
        )

    # Concatenate all video streams
    concat_inputs = "".join(f"[v{i}]" for i in range(len(images)))
    filter_parts.append(f"{concat_inputs}concat=n={len(images)}:v=1:a=0[outv]")

    filter_complex = ";".join(filter_parts)

    cmd = [
        "ffmpeg", "-y",
        *inputs,
        "-i", str(audio_path),
        "-filter_complex", filter_complex,
        "-map", "[outv]",
        "-map", f"{len(images)}:a",
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "23",
        "-c:a", "aac",
        "-b:a", "192k",
        "-shortest",
        "-movflags", "+faststart",
        str(video_path)
    ]

    log(f"  Assembling video ({len(images)} images, {total_duration:.1f}s)...")
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)

    if result.returncode != 0:
        log(f"  FFmpeg error: {result.stderr[-500:]}")
        raise RuntimeError(f"FFmpeg failed: {result.returncode}")

    log(f"  Video assembled: {video_path} ({os.path.getsize(video_path) / 1024 / 1024:.1f} MB)")
    return video_path


# ── Step 5: YouTube Upload ──────────────────────────────────

def upload_to_youtube(
    video_path: Path,
    title: str,
    description: str,
    tags: list[str],
    channel_dir: Path,
) -> str | None:
    """Upload video to YouTube using the YouTube Data API v3.

    Requires google-auth and google-api-python-client.
    Credentials should be in $CHANNEL_DIR/youtube_credentials.json
    """
    creds_path = channel_dir / "youtube_credentials.json"

    if not creds_path.exists():
        log("  WARNING: No YouTube credentials found. Video saved locally only.")
        log(f"  Video at: {video_path}")
        return None

    try:
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload

        creds = Credentials.from_authorized_user_file(str(creds_path))
        youtube = build("youtube", "v3", credentials=creds)

        body = {
            "snippet": {
                "title": title[:100],
                "description": description[:5000],
                "tags": tags[:15],
                "categoryId": "27",  # Education
            },
            "status": {
                "privacyStatus": "private",  # Start private, review before publishing
                "selfDeclaredMadeForKids": False,
            },
        }

        log(f"  Uploading to YouTube: {title}")
        media = MediaFileUpload(str(video_path), chunksize=-1, resumable=True)
        request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
        response = request.execute()

        video_id = response.get("id")
        log(f"  Uploaded: https://youtube.com/watch?v={video_id}")
        return video_id

    except ImportError:
        log("  WARNING: google-api-python-client not installed. Skipping upload.")
        return None
    except Exception as e:
        log(f"  Upload failed: {e}")
        return None


# ── Main ────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Faceless Factory Video Pipeline")
    parser.add_argument("--channel-dir", required=True, help="Path to channel directory")
    parser.add_argument("--script-file", help="Path to script JSON file")
    parser.add_argument("--script-text", help="Raw script text (alternative to --script-file)")
    parser.add_argument("--title", default="Untitled", help="Video title")
    parser.add_argument("--description", default="", help="Video description")
    parser.add_argument("--tags", default="", help="Comma-separated tags")
    parser.add_argument("--dry-run", action="store_true", help="Generate but don't upload")
    args = parser.parse_args()

    channel_dir = Path(args.channel_dir)
    output_dir = channel_dir / "output"
    output_dir.mkdir(exist_ok=True)

    # Load channel config
    config_path = channel_dir / "config.json"
    config = json.loads(config_path.read_text()) if config_path.exists() else {}
    image_style = config.get("image_style", "")
    voice_id = config.get("voice_id", "")
    format_type = config.get("format", "long-form")

    # Load script
    if args.script_file:
        script_data = json.loads(Path(args.script_file).read_text())
        script_text = script_data["script"]
        title = script_data.get("title", args.title)
        description = script_data.get("description", args.description)
        tags = script_data.get("tags", args.tags.split(",") if args.tags else [])
        image_prompts = script_data.get("image_prompts", [])
    else:
        script_text = args.script_text or ""
        title = args.title
        description = args.description
        tags = args.tags.split(",") if args.tags else []
        # Generate basic image prompts from script sections
        image_prompts = [{"prompt": f"cinematic historical illustration, {image_style}", "duration_seconds": 30}]
        for i in range(0, len(script_text), 200):
            chunk = script_text[i:i+200].replace("\n", " ")[:80]
            image_prompts.append({"prompt": f"{chunk}, {image_style}", "duration_seconds": 30})

    if not script_text:
        log("ERROR: No script provided.")
        sys.exit(1)

    log(f"Channel: {config.get('name', 'unknown')}")
    log(f"Title: {title}")
    log(f"Script length: {len(script_text)} chars, ~{len(script_text.split())} words")
    log(f"Format: {format_type}")
    log("")

    # Run pipeline
    log("Step 1/5: Generating images...")
    images = generate_images(image_prompts, output_dir, image_style)

    log("Step 2/5: Synthesizing voiceover...")
    audio = synthesize_voice(script_text, voice_id, output_dir)

    log("Step 3/5: Generating captions...")
    captions = generate_captions(audio, output_dir)

    log("Step 4/5: Assembling video...")
    video = assemble_video(images, audio, captions, output_dir, format_type)

    if args.dry_run:
        log("Step 5/5: Dry run — skipping upload.")
        video_id = None
    else:
        log("Step 5/5: Uploading to YouTube...")
        video_id = upload_to_youtube(video, title, description, tags, channel_dir)

    # Write result
    result = {
        "video_path": str(video),
        "video_id": video_id,
        "title": title,
        "uploaded": video_id is not None,
    }
    result_path = output_dir / "last_run.json"
    result_path.write_text(json.dumps(result, indent=2))

    log("")
    log(f"DONE. Video: {video}")
    if video_id:
        log(f"YouTube: https://youtube.com/watch?v={video_id}")


if __name__ == "__main__":
    main()
