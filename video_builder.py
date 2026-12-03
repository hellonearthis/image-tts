"""FFmpeg video assembly for attaching a TTS audio track to a still image."""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

TWITTER_PRESETS: dict[str, tuple[int, int] | None] = {
    "twitter_auto": None,
    "twitter_16_9": (16, 9),
    "twitter_1_1": (1, 1),
    "twitter_9_16": (9, 16),
}

RESOLUTION_PRESETS: tuple[str, ...] = tuple(TWITTER_PRESETS.keys())

_LEGACY_PRESET_ALIASES: dict[str, str] = {
    "original": "twitter_auto",
    "1080p_landscape": "twitter_16_9",
    "1080p_portrait": "twitter_9_16",
    "1080_square": "twitter_1_1",
}

_FALLBACK_PAD_EXPRESSIONS: dict[str, str] = {
    "twitter_auto": "pad=ceil(iw/2)*2:ceil(ih/2)*2:(ow-iw)/2:(oh-ih)/2:color=black",
    "twitter_16_9": (
        "pad=max(ceil(iw/2)*2\\,ceil(ih*16/9/2)*2):"
        "max(ceil(ih/2)*2\\,ceil(iw*9/16/2)*2):"
        "(ow-iw)/2:(oh-ih)/2:color=black"
    ),
    "twitter_1_1": (
        "pad=max(ceil(iw/2)*2\\,ceil(ih/2)*2):"
        "max(ceil(iw/2)*2\\,ceil(ih/2)*2):"
        "(ow-iw)/2:(oh-ih)/2:color=black"
    ),
    "twitter_9_16": (
        "pad=max(ceil(iw/2)*2\\,ceil(ih*9/16/2)*2):"
        "max(ceil(ih/2)*2\\,ceil(iw*16/9/2)*2):"
        "(ow-iw)/2:(oh-ih)/2:color=black"
    ),
}

_UNSAFE_STEM_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _find_binary(name: str, fallback_path: str) -> str | None:
    resolved = shutil.which(name)
    if resolved:
        return resolved
    fallback = Path(fallback_path)
    if fallback.is_file():
        return str(fallback)
    return None


def find_ffmpeg() -> str:
    """Locate ffmpeg executable or raise FileNotFoundError."""
    binary = _find_binary("ffmpeg", r"C:\ffmpeg\bin\ffmpeg.exe")
    if not binary:
        raise FileNotFoundError(
            "ffmpeg executable was not found on PATH or at C:\\ffmpeg\\bin\\ffmpeg.exe."
        )
    return binary


def find_ffprobe() -> str | None:
    """Locate ffprobe executable if available."""
    return _find_binary("ffprobe", r"C:\ffmpeg\bin\ffprobe.exe")


def normalize_resolution_preset(resolution_preset: str) -> str:
    """Resolve preset names and legacy aliases, raising ValueError if unsupported."""
    key = (resolution_preset or "twitter_auto").strip()
    resolved = _LEGACY_PRESET_ALIASES.get(key, key)
    if resolved not in TWITTER_PRESETS:
        supported = ", ".join(RESOLUTION_PRESETS)
        raise ValueError(
            f"Unsupported resolution preset {resolution_preset!r} (expected one of: {supported})"
        )
    return resolved


def _ceil_even(value: float) -> int:
    rounded = math.ceil(value)
    if rounded % 2 != 0:
        rounded += 1
    return max(32, rounded)


def _pad_canvas_for_ratio(width: int, height: int, ratio_w: int, ratio_h: int) -> tuple[int, int]:
    target_ratio = ratio_w / ratio_h
    if width >= height * target_ratio:
        out_w = _ceil_even(width)
        out_h = _ceil_even(max(height, out_w / target_ratio))
    else:
        out_h = _ceil_even(height)
        out_w = _ceil_even(max(width, out_h * target_ratio))
    return out_w, out_h


def compute_twitter_canvas(
    width: int,
    height: int,
    preset: str = "twitter_auto",
) -> tuple[int, int]:
    """Compute pad-only even canvas dimensions >= (width, height) for Twitter aspect ratios."""
    if width <= 0 or height <= 0:
        raise ValueError(f"Image dimensions must be positive (got {width}x{height}).")

    resolved = normalize_resolution_preset(preset)
    ratio = TWITTER_PRESETS[resolved]
    if ratio is not None:
        return _pad_canvas_for_ratio(width, height, ratio[0], ratio[1])

    candidates = (
        _pad_canvas_for_ratio(width, height, 16, 9),
        _pad_canvas_for_ratio(width, height, 9, 16),
        _pad_canvas_for_ratio(width, height, 1, 1),
    )
    return min(candidates, key=lambda dims: dims[0] * dims[1])


def probe_image_dimensions(image_path: str | Path) -> tuple[int, int]:
    """Probe source image (width, height) using ffprobe."""
    ffprobe = find_ffprobe()
    if not ffprobe:
        raise FileNotFoundError(
            "ffprobe executable was not found on PATH or at C:\\ffmpeg\\bin\\ffprobe.exe."
        )

    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "json",
            str(image_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        stderr_tail = (proc.stderr or "").strip()[-400:]
        raise RuntimeError(f"Unable to probe image dimensions: {stderr_tail}")

    payload = json.loads(proc.stdout)
    streams = payload.get("streams") or []
    if not streams:
        raise RuntimeError(f"No video/image stream found in {image_path}")

    width = streams[0].get("width")
    height = streams[0].get("height")
    if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
        raise RuntimeError(f"Invalid image dimensions returned by ffprobe for {image_path}")

    return width, height


def build_video_filter(
    resolution_preset: str,
    width: int | None = None,
    height: int | None = None,
) -> str:
    """Return a pad-only FFmpeg -vf filter that conforms to Twitter ratios without shrinking."""
    resolved = normalize_resolution_preset(resolution_preset)
    if width is not None and height is not None:
        out_w, out_h = compute_twitter_canvas(width, height, resolved)
        return f"pad={out_w}:{out_h}:(ow-iw)/2:(oh-ih)/2:color=black"
    return _FALLBACK_PAD_EXPRESSIONS[resolved]


def sanitize_output_stem(name: str) -> str:
    """Sanitize a user-provided filename stem into a safe cross-platform stem."""
    raw = (name or "").strip()
    if raw:
        base = raw.replace("\\", "/").split("/")[-1]
        if base.lower().endswith(".mp4"):
            base = base[:-4]
        cleaned = _UNSAFE_STEM_RE.sub("_", base).strip("._-")
        if cleaned:
            return cleaned[:80]
    return f"image_tts_{datetime.now().strftime('%Y%m%d_%H%M%S')}"


def probe_video_metadata(video_path: str | Path) -> dict[str, object]:
    """Inspect duration and video stream dimensions via ffprobe when available."""
    ffprobe = find_ffprobe()
    if not ffprobe:
        return {"duration_seconds": None, "width": None, "height": None}

    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,width,height",
            "-of",
            "json",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return {"duration_seconds": None, "width": None, "height": None}

    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"duration_seconds": None, "width": None, "height": None}

    duration: float | None = None
    fmt_duration = (payload.get("format") or {}).get("duration")
    if fmt_duration is not None:
        try:
            duration = round(float(fmt_duration), 3)
        except (TypeError, ValueError):
            duration = None

    width: int | None = None
    height: int | None = None
    for stream in payload.get("streams") or []:
        if stream.get("codec_type") == "video":
            w = stream.get("width")
            h = stream.get("height")
            if isinstance(w, int) and isinstance(h, int):
                width = w
                height = h
            break

    return {"duration_seconds": duration, "width": width, "height": height}


def create_video_from_image_and_audio(
    image_path: str | Path,
    audio_path: str | Path,
    output_path: str | Path,
    *,
    resolution: str = "twitter_auto",
    fps: int = 30,
) -> dict[str, object]:
    """Encode a still image and audio file into a Twitter-compatible H.264/AAC MP4 without shrinking."""
    src_image = Path(image_path)
    src_audio = Path(audio_path)
    dest_video = Path(output_path)

    if not src_image.is_file():
        raise FileNotFoundError(f"Image file not found: {src_image}")
    if not src_audio.is_file():
        raise FileNotFoundError(f"Audio file not found: {src_audio}")

    ffmpeg = find_ffmpeg()
    try:
        src_width, src_height = probe_image_dimensions(src_image)
    except FileNotFoundError:
        src_width, src_height = None, None

    vf = build_video_filter(resolution, src_width, src_height)
    dest_video.parent.mkdir(parents=True, exist_ok=True)

    command = [
        ffmpeg,
        "-y",
        "-loop",
        "1",
        "-framerate",
        str(int(fps)),
        "-i",
        str(src_image),
        "-i",
        str(src_audio),
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-tune",
        "stillimage",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-shortest",
        "-movflags",
        "+faststart",
        str(dest_video),
    ]

    proc = subprocess.run(command, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        stderr_tail = (proc.stderr or "").strip()[-1200:]
        raise RuntimeError(f"ffmpeg exited with code {proc.returncode}: {stderr_tail}")

    if not dest_video.is_file() or dest_video.stat().st_size == 0:
        raise RuntimeError("ffmpeg completed without producing a non-empty output file.")

    probed = probe_video_metadata(dest_video)
    return {
        "output_path": str(dest_video),
        "file_size_bytes": dest_video.stat().st_size,
        "duration_seconds": probed["duration_seconds"],
        "width": probed["width"],
        "height": probed["height"],
    }
