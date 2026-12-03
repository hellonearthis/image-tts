"""Local HTTP studio server for Image TTS Video Studio."""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import mimetypes
import os
import re
import subprocess
import sys
import uuid
import webbrowser
from dataclasses import dataclass
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from tts_engine import KokoroSynthesizer
from video_builder import (
    create_video_from_image_and_audio,
    find_ffmpeg,
    sanitize_output_stem,
)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
OUTPUT_DIR = BASE_DIR / "output"
PREVIEW_DIR = BASE_DIR / ".cache" / "previews"

MAX_REQUEST_BODY_BYTES = 50 * 1024 * 1024  # 50 MB

_DATA_URL_RE = re.compile(r"^data:([^;,]+);base64,(.+)$", re.DOTALL | re.IGNORECASE)
_MIME_TO_EXT: dict[str, str] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
    "image/x-ms-bmp": ".bmp",
    "image/gif": ".gif",
}
_ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}

_STATIC_MIME_TYPES: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


@dataclass(frozen=True)
class AppContext:
    """Shared immutable configuration and thread-safe synthesizer handle."""

    synthesizer: KokoroSynthesizer
    output_dir: Path
    preview_dir: Path
    static_dir: Path


def _is_safe_filename(name: str) -> bool:
    if not name or name in {".", ".."}:
        return False
    if "/" in name or "\\" in name:
        return False
    return Path(name).name == name


def _unique_mp4_path(output_dir: Path, requested_name: str) -> Path:
    stem = sanitize_output_stem(requested_name)
    candidate = output_dir / f"{stem}.mp4"
    if not candidate.exists():
        return candidate
    suffix_idx = 2
    while True:
        numbered = output_dir / f"{stem}_{suffix_idx}.mp4"
        if not numbered.exists():
            return numbered
        suffix_idx += 1


def _decode_image_data_url(data_url: str, filename_hint: str) -> tuple[bytes, str]:
    match = _DATA_URL_RE.match((data_url or "").strip())
    if not match:
        raise ValueError("Invalid image data URL.")

    mime_type = match.group(1).strip().lower()
    raw_b64 = match.group(2).strip()

    ext = _MIME_TO_EXT.get(mime_type)
    if ext is None:
        hint_ext = Path(filename_hint or "").suffix.lower()
        if hint_ext in _ALLOWED_IMAGE_EXTS:
            ext = hint_ext
        else:
            raise ValueError(f"Unsupported image format: {mime_type}")

    try:
        image_bytes = base64.b64decode(raw_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Corrupt base64 image payload.") from exc

    if not image_bytes:
        raise ValueError("Uploaded image is empty.")

    return image_bytes, ext


def _parse_range_header(range_header: str, file_size: int) -> tuple[int, int] | None:
    if not range_header.startswith("bytes="):
        return None
    spec = range_header[6:].strip()
    if "," in spec or "-" not in spec:
        return None
    start_str, end_str = spec.split("-", 1)
    if start_str == "" and end_str == "":
        return None
    if start_str == "":
        suffix_len = int(end_str)
        if suffix_len <= 0:
            return None
        start = max(0, file_size - suffix_len)
        end = file_size - 1
        return start, end
    start = int(start_str)
    end = int(end_str) if end_str else file_size - 1
    if start < 0 or start >= file_size or end < start:
        return None
    return start, min(end, file_size - 1)


def _list_output_videos(output_dir: Path) -> list[dict[str, object]]:
    if not output_dir.is_dir():
        return []
    entries: list[tuple[float, dict[str, object]]] = []
    for path in output_dir.iterdir():
        if not path.is_file() or path.suffix.lower() != ".mp4":
            continue
        stat = path.stat()
        encoded_name = quote(path.name)
        modified_iso = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat()
        entries.append(
            (
                stat.st_mtime,
                {
                    "filename": path.name,
                    "url": f"/api/media/output/{encoded_name}",
                    "download_url": f"/api/media/output/{encoded_name}?download=1",
                    "size_bytes": stat.st_size,
                    "modified_at": modified_iso,
                    "saved_path": str(path),
                },
            )
        )
    entries.sort(key=lambda item: item[0], reverse=True)
    return [item[1] for item in entries]


def _open_folder_in_explorer(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(str(folder))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(folder)])
    else:
        subprocess.Popen(["xdg-open", str(folder)])


def _make_handler(ctx: AppContext) -> type[BaseHTTPRequestHandler]:
    class StudioRequestHandler(BaseHTTPRequestHandler):
        server_version = "ImageTTSStudio/1.0"

        def log_message(self, format: str, *args: object) -> None:
            # Keep console logs clean while still surfacing errors if needed.
            return

        def _send_json(self, status: HTTPStatus, payload: object) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_error_json(self, status: HTTPStatus, message: str) -> None:
            self._send_json(status, {"ok": False, "error": message})

        def _read_json_body(self) -> dict[str, object]:
            raw_len = self.headers.get("Content-Length")
            if raw_len is None:
                raise ValueError("Missing Content-Length header.")
            try:
                content_length = int(raw_len)
            except ValueError as exc:
                raise ValueError("Invalid Content-Length header.") from exc
            if content_length <= 0:
                raise ValueError("Request body is empty.")
            if content_length > MAX_REQUEST_BODY_BYTES:
                raise ValueError("Request payload exceeds 50 MB limit.")

            raw_bytes = self.rfile.read(content_length)
            try:
                parsed = json.loads(raw_bytes.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError("Request body must be valid UTF-8 JSON.") from exc
            if not isinstance(parsed, dict):
                raise ValueError("JSON body must be an object.")
            return parsed

        def _serve_file(self, file_path: Path, content_type: str, download: bool = False) -> None:
            if not file_path.is_file():
                self._send_error_json(HTTPStatus.NOT_FOUND, "File not found.")
                return

            file_size = file_path.stat().st_size
            range_header = self.headers.get("Range")
            byte_range: tuple[int, int] | None = None
            if range_header:
                try:
                    byte_range = _parse_range_header(range_header, file_size)
                except ValueError:
                    byte_range = None
                if byte_range is None:
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("Content-Range", f"bytes */{file_size}")
                    self.end_headers()
                    return

            if byte_range is not None:
                start, end = byte_range
                length = end - start + 1
                self.send_response(HTTPStatus.PARTIAL_CONTENT)
                self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
            else:
                start = 0
                length = file_size
                self.send_response(HTTPStatus.OK)

            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            if download:
                safe_name = file_path.name.replace('"', "")
                self.send_header("Content-Disposition", f'attachment; filename="{safe_name}"')
            self.end_headers()

            with file_path.open("rb") as fh:
                fh.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = fh.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)

            if path == "/":
                self._serve_file(ctx.static_dir / "index.html", "text/html; charset=utf-8")
                return

            if path.startswith("/static/"):
                rel = unquote(path[len("/static/"):])
                static_root = ctx.static_dir.resolve()
                target = (static_root / rel).resolve()
                if target != static_root and static_root not in target.parents:
                    self._send_error_json(HTTPStatus.FORBIDDEN, "Forbidden.")
                    return
                mime = _STATIC_MIME_TYPES.get(
                    target.suffix.lower(),
                    mimetypes.guess_type(str(target))[0] or "application/octet-stream",
                )
                self._serve_file(target, mime)
                return

            if path == "/api/health":
                try:
                    find_ffmpeg()
                    ffmpeg_ok = True
                except FileNotFoundError:
                    ffmpeg_ok = False
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "ffmpeg_available": ffmpeg_ok,
                        "output_dir": str(ctx.output_dir),
                        "voices_count": len(ctx.synthesizer.list_voices()),
                    },
                )
                return

            if path == "/api/voices":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "voices": ctx.synthesizer.list_voices(),
                        "default_voice": "af_heart",
                        "default_speed": 1.2,
                    },
                )
                return

            if path == "/api/outputs":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "outputs": _list_output_videos(ctx.output_dir),
                    },
                )
                return

            if path.startswith("/api/media/output/"):
                filename = unquote(path[len("/api/media/output/"):])
                if not _is_safe_filename(filename):
                    self._send_error_json(HTTPStatus.BAD_REQUEST, "Invalid filename.")
                    return
                download = query.get("download", ["0"])[0] == "1"
                self._serve_file(ctx.output_dir / filename, "video/mp4", download=download)
                return

            if path.startswith("/api/media/preview/"):
                filename = unquote(path[len("/api/media/preview/"):])
                if not _is_safe_filename(filename):
                    self._send_error_json(HTTPStatus.BAD_REQUEST, "Invalid filename.")
                    return
                download = query.get("download", ["0"])[0] == "1"
                self._serve_file(ctx.preview_dir / filename, "audio/wav", download=download)
                return

            self._send_error_json(HTTPStatus.NOT_FOUND, "Endpoint not found.")

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/open-output-folder":
                try:
                    _open_folder_in_explorer(ctx.output_dir)
                except Exception as exc:
                    self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))
                    return
                self._send_json(HTTPStatus.OK, {"ok": True, "output_dir": str(ctx.output_dir)})
                return

            if path == "/api/preview-tts":
                try:
                    payload = self._read_json_body()
                    text = str(payload.get("text") or "")
                    voice = str(payload.get("voice") or "af_heart")
                    speed = float(payload.get("speed") if payload.get("speed") is not None else 1.2)
                    pad_start = float(payload.get("pad_start") if payload.get("pad_start") is not None else 0.25)
                    pad_end = float(payload.get("pad_end") if payload.get("pad_end") is not None else 0.5)
                except (ValueError, TypeError) as exc:
                    self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
                    return

                preview_filename = f"preview_{uuid.uuid4().hex[:12]}.wav"
                wav_path = ctx.preview_dir / preview_filename
                try:
                    meta = ctx.synthesizer.synthesize_to_wav(
                        text,
                        wav_path,
                        voice=voice,
                        speed=speed,
                        pad_start_sec=pad_start,
                        pad_end_sec=pad_end,
                    )
                except ValueError as exc:
                    self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
                    return
                except Exception as exc:
                    self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, f"TTS failed: {exc}")
                    return

                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "audio_url": f"/api/media/preview/{quote(preview_filename)}",
                        "duration_seconds": meta["duration_seconds"],
                        "chunks": meta["chunks"],
                    },
                )
                return

            if path == "/api/render-video":
                try:
                    payload = self._read_json_body()
                    image_data_url = str(payload.get("image_data_url") or "")
                    image_filename = str(payload.get("image_filename") or "image.png")
                    text = str(payload.get("text") or "")
                    voice = str(payload.get("voice") or "af_heart")
                    speed = float(payload.get("speed") if payload.get("speed") is not None else 1.2)
                    resolution = str(payload.get("resolution") or "twitter_auto")
                    pad_start = float(payload.get("pad_start") if payload.get("pad_start") is not None else 0.25)
                    pad_end = float(payload.get("pad_end") if payload.get("pad_end") is not None else 0.5)
                    output_name = str(payload.get("output_name") or "")

                    image_bytes, image_ext = _decode_image_data_url(image_data_url, image_filename)
                except (ValueError, TypeError) as exc:
                    self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
                    return

                job_id = uuid.uuid4().hex[:12]
                ctx.preview_dir.mkdir(parents=True, exist_ok=True)
                ctx.output_dir.mkdir(parents=True, exist_ok=True)

                temp_image_path = ctx.preview_dir / f"img_{job_id}{image_ext}"
                temp_wav_path = ctx.preview_dir / f"tts_{job_id}.wav"

                requested_stem = output_name.strip() or Path(image_filename).stem
                dest_mp4_path = _unique_mp4_path(ctx.output_dir, requested_stem)

                try:
                    temp_image_path.write_bytes(image_bytes)
                    ctx.synthesizer.synthesize_to_wav(
                        text,
                        temp_wav_path,
                        voice=voice,
                        speed=speed,
                        pad_start_sec=pad_start,
                        pad_end_sec=pad_end,
                    )
                    video_meta = create_video_from_image_and_audio(
                        temp_image_path,
                        temp_wav_path,
                        dest_mp4_path,
                        resolution=resolution,
                    )
                except ValueError as exc:
                    self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
                    return
                except Exception as exc:
                    self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, f"Render failed: {exc}")
                    return
                finally:
                    for tmp in (temp_image_path, temp_wav_path):
                        try:
                            tmp.unlink(missing_ok=True)
                        except OSError:
                            pass

                encoded_name = quote(dest_mp4_path.name)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "video_url": f"/api/media/output/{encoded_name}",
                        "download_url": f"/api/media/output/{encoded_name}?download=1",
                        "filename": dest_mp4_path.name,
                        "saved_path": str(dest_mp4_path),
                        "duration_seconds": video_meta["duration_seconds"],
                        "width": video_meta["width"],
                        "height": video_meta["height"],
                        "file_size_bytes": video_meta["file_size_bytes"],
                    },
                )
                return

            self._send_error_json(HTTPStatus.NOT_FOUND, "Endpoint not found.")

    return StudioRequestHandler


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    *,
    synthesizer: KokoroSynthesizer | None = None,
    output_dir: Path = OUTPUT_DIR,
    preview_dir: Path = PREVIEW_DIR,
    static_dir: Path = STATIC_DIR,
) -> ThreadingHTTPServer:
    """Create and configure the ThreadingHTTPServer for Image TTS Studio."""
    output_dir.mkdir(parents=True, exist_ok=True)
    preview_dir.mkdir(parents=True, exist_ok=True)

    synth = synthesizer if synthesizer is not None else KokoroSynthesizer()
    ctx = AppContext(
        synthesizer=synth,
        output_dir=output_dir,
        preview_dir=preview_dir,
        static_dir=static_dir,
    )
    handler_cls = _make_handler(ctx)
    return ThreadingHTTPServer((host, port), handler_cls)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="image-tts-server",
        description="Start the Image TTS Video Studio local web server.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1).")
    parser.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765).")
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not automatically open the studio URL in a browser.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    print("Loading Kokoro ONNX TTS engine...")
    server = create_server(args.host, args.port)
    bound_host, bound_port = server.server_address[:2]
    url = f"http://{bound_host}:{bound_port}"
    print(f"Image TTS Video Studio running at {url}")
    print(f"Saved videos directory: {OUTPUT_DIR}")
    print("Press Ctrl+C to stop.")

    if not args.no_browser:
        webbrowser.open(url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
    finally:
        server.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
