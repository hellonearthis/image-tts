"""Command-line interface for generating an MP4 video from an image and TTS text."""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from tts_engine import KokoroSynthesizer
from video_builder import (
    RESOLUTION_PRESETS,
    create_video_from_image_and_audio,
    sanitize_output_stem,
)

BASE_DIR = Path(__file__).resolve().parent


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="image-tts",
        description="Generate a Kokoro TTS narration from text and attach it to an image as an MP4 video.",
    )
    parser.add_argument(
        "--image",
        required=True,
        help="Path to the source image (png, jpg, webp, bmp, gif).",
    )
    text_group = parser.add_mutually_exclusive_group(required=True)
    text_group.add_argument(
        "--text",
        help="Text string to speak.",
    )
    text_group.add_argument(
        "--text-file",
        help="Path to a UTF-8 text file to speak.",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Output MP4 path (default: ./output/<image_stem>_tts.mp4).",
    )
    parser.add_argument(
        "--voice",
        default="af_heart",
        help="Kokoro voice name (default: af_heart).",
    )
    parser.add_argument(
        "--speed",
        type=float,
        default=1.2,
        help="Speech speed multiplier between 0.5 and 2.5 (default: 1.2).",
    )
    parser.add_argument(
        "--resolution",
        choices=list(RESOLUTION_PRESETS),
        default="twitter_auto",
        help="Twitter/X non-shrinking aspect ratio preset (default: twitter_auto).",
    )
    parser.add_argument(
        "--pad-start",
        type=float,
        default=0.25,
        help="Leading silence in seconds (default: 0.25).",
    )
    parser.add_argument(
        "--pad-end",
        type=float,
        default=0.5,
        help="Trailing silence in seconds (default: 0.5).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)

    image_path = Path(args.image).expanduser().resolve()
    if not image_path.is_file():
        print(f"Error: Image file not found: {image_path}", file=sys.stderr)
        return 1

    if args.text_file is not None:
        text_path = Path(args.text_file).expanduser().resolve()
        if not text_path.is_file():
            print(f"Error: Text file not found: {text_path}", file=sys.stderr)
            return 1
        text = text_path.read_text(encoding="utf-8")
    else:
        text = args.text or ""

    if args.output:
        output_path = Path(args.output).expanduser().resolve()
    else:
        stem = sanitize_output_stem(f"{image_path.stem}_tts")
        output_path = BASE_DIR / "output" / f"{stem}.mp4"

    synthesizer = KokoroSynthesizer()

    with tempfile.TemporaryDirectory(prefix="image_tts_cli_") as tmp_dir:
        wav_path = Path(tmp_dir) / "narration.wav"
        tts_meta = synthesizer.synthesize_to_wav(
            text,
            wav_path,
            voice=args.voice,
            speed=args.speed,
            pad_start_sec=args.pad_start,
            pad_end_sec=args.pad_end,
        )
        video_meta = create_video_from_image_and_audio(
            image_path,
            wav_path,
            output_path,
            resolution=args.resolution,
        )

    print(
        f"Saved video: {video_meta['output_path']} "
        f"({video_meta['width']}x{video_meta['height']}, "
        f"{video_meta['duration_seconds']}s, "
        f"{tts_meta['chunks']} TTS chunk(s))"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
