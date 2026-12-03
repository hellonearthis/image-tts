"""Unit and integration tests for Image TTS Video Studio."""

from __future__ import annotations

import base64
import json
import struct
import subprocess
import tempfile
import threading
import unittest
import urllib.request
import zlib
from pathlib import Path

from server import STATIC_DIR, create_server
from text_chunker import chunk_text_for_tts, normalize_text
from tts_engine import KokoroSynthesizer, infer_lang_from_voice
from video_builder import (
    build_video_filter,
    compute_twitter_canvas,
    create_video_from_image_and_audio,
    find_ffprobe,
    sanitize_output_stem,
)


def make_solid_png(width: int, height: int, rgb: tuple[int, int, int] = (40, 120, 210)) -> bytes:
    """Create a valid RGB PNG byte string using only stdlib zlib and struct."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        return struct.pack("!I", len(data)) + body + struct.pack("!I", zlib.crc32(body) & 0xFFFFFFFF)

    r, g, b = rgb
    row = b"\x00" + bytes([r, g, b]) * width
    raw_scanlines = row * height
    ihdr = struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw_scanlines, level=6))
        + chunk(b"IEND", b"")
    )


def ffprobe_streams(video_path: Path) -> dict[str, object]:
    ffprobe = find_ffprobe()
    assert ffprobe is not None, "ffprobe must be available for integration tests"
    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,codec_name,width,height,avg_frame_rate",
            "-of",
            "json",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


class UnitTests(unittest.TestCase):
    def test_normalize_and_chunk_text(self) -> None:
        self.assertEqual(normalize_text("   \n\n  "), "")
        self.assertEqual(normalize_text("Hello   world.\n\n  Next   line! "), "Hello world.\nNext line!")
        self.assertEqual(chunk_text_for_tts("   "), [])

        long_text = (
            "First short sentence. "
            "Second sentence has enough clauses, with commas and details, to test splitting cleanly; "
            "and a third sentence follows right after."
        )
        chunks = chunk_text_for_tts(long_text, first_chunk_max_chars=50, max_chunk_chars=90)
        self.assertGreaterEqual(len(chunks), 2)
        self.assertLessEqual(len(chunks[0]), 50)
        for chunk in chunks[1:]:
            self.assertLessEqual(len(chunk), 90)

    def test_infer_lang_from_voice(self) -> None:
        self.assertEqual(infer_lang_from_voice("af_heart"), "en-us")
        self.assertEqual(infer_lang_from_voice("am_adam"), "en-us")
        self.assertEqual(infer_lang_from_voice("bf_emma"), "en-gb")
        self.assertEqual(infer_lang_from_voice("jf_alpha"), "ja")
        self.assertEqual(infer_lang_from_voice("zf_xiaobei"), "cmn")
        self.assertEqual(infer_lang_from_voice("unknown_voice"), "en-us")

    def test_compute_twitter_canvas_never_shrinks(self) -> None:
        # Odd dimensions: padded up to 1:1 (minimum padding area) without shrinking
        self.assertEqual(compute_twitter_canvas(123, 97, "twitter_auto"), (124, 124))
        # Large image: padded to 16:9, NOT shrunk to 1920x1080
        self.assertEqual(compute_twitter_canvas(2560, 1600, "twitter_16_9"), (2846, 1600))
        # Ultra-wide: picks 16:9 and keeps width 250
        self.assertEqual(compute_twitter_canvas(250, 80, "twitter_auto"), (250, 142))
        # Tall portrait: picks 9:16 and keeps height 300
        self.assertEqual(compute_twitter_canvas(100, 300, "twitter_auto"), (170, 300))
        # Tiny image: meets 32x32 Twitter minimum without shrinking
        self.assertEqual(compute_twitter_canvas(10, 10, "twitter_auto"), (32, 32))

    def test_build_video_filter(self) -> None:
        self.assertEqual(
            build_video_filter("twitter_auto", 123, 97),
            "pad=124:124:(ow-iw)/2:(oh-ih)/2:color=black",
        )
        self.assertEqual(
            build_video_filter("twitter_16_9", 2560, 1600),
            "pad=2846:1600:(ow-iw)/2:(oh-ih)/2:color=black",
        )
        self.assertEqual(
            build_video_filter("1080p_portrait", 100, 300),
            "pad=170:300:(ow-iw)/2:(oh-ih)/2:color=black",
        )
        self.assertNotIn("scale=", build_video_filter("twitter_1_1", 400, 300))
        with self.assertRaises(ValueError):
            build_video_filter("4k_invalid")

    def test_sanitize_output_stem(self) -> None:
        self.assertEqual(sanitize_output_stem("../../evil/path/my clip!.mp4"), "my_clip")
        self.assertEqual(sanitize_output_stem("hello-world_01"), "hello-world_01")
        fallback = sanitize_output_stem("   ...   ")
        self.assertTrue(fallback.startswith("image_tts_"))


class IntegrationTests(unittest.TestCase):
    synthesizer: KokoroSynthesizer

    @classmethod
    def setUpClass(cls) -> None:
        cls.synthesizer = KokoroSynthesizer()

    def test_synthesize_and_mux_odd_dimension_png(self) -> None:
        with tempfile.TemporaryDirectory(prefix="image_tts_test_") as tmp_dir:
            tmp = Path(tmp_dir)
            png_path = tmp / "odd_123x97.png"
            wav_path = tmp / "speech.wav"
            mp4_path = tmp / "out.mp4"

            png_path.write_bytes(make_solid_png(123, 97))
            tts_meta = self.synthesizer.synthesize_to_wav(
                "Testing image and speech video output.",
                wav_path,
                voice="af_heart",
            )
            self.assertTrue(wav_path.is_file())
            self.assertGreater(float(tts_meta["duration_seconds"]), 0.5)

            video_meta = create_video_from_image_and_audio(
                png_path,
                wav_path,
                mp4_path,
                resolution="twitter_auto",
            )
            self.assertTrue(mp4_path.is_file())
            self.assertGreater(int(video_meta["file_size_bytes"]), 0)

            probed = ffprobe_streams(mp4_path)
            duration = float(probed["format"]["duration"])
            self.assertGreater(duration, 0.5)

            streams = probed["streams"]
            video_streams = [s for s in streams if s["codec_type"] == "video"]
            audio_streams = [s for s in streams if s["codec_type"] == "audio"]
            self.assertEqual(len(video_streams), 1)
            self.assertEqual(len(audio_streams), 1)
            self.assertEqual(video_streams[0]["codec_name"], "h264")
            self.assertEqual(audio_streams[0]["codec_name"], "aac")
            self.assertEqual(video_streams[0]["width"], 124)
            self.assertEqual(video_streams[0]["height"], 124)
            self.assertEqual(video_streams[0]["avg_frame_rate"], "30/1")

    def test_http_server_endpoints_and_range_requests(self) -> None:
        with tempfile.TemporaryDirectory(prefix="image_tts_http_") as tmp_dir:
            tmp = Path(tmp_dir)
            output_dir = tmp / "output"
            preview_dir = tmp / "preview"

            httpd = create_server(
                "127.0.0.1",
                0,
                synthesizer=self.synthesizer,
                output_dir=output_dir,
                preview_dir=preview_dir,
                static_dir=STATIC_DIR,
            )
            port = httpd.server_address[1]
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()

            try:
                base_url = f"http://127.0.0.1:{port}"

                with urllib.request.urlopen(f"{base_url}/api/health", timeout=10) as resp:
                    self.assertEqual(resp.status, 200)
                    health = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(health["ok"])
                    self.assertTrue(health["ffmpeg_available"])
                    self.assertGreater(health["voices_count"], 10)

                with urllib.request.urlopen(f"{base_url}/api/voices", timeout=10) as resp:
                    self.assertEqual(resp.status, 200)
                    voices_data = json.loads(resp.read().decode("utf-8"))
                    self.assertIn("af_heart", voices_data["voices"])
                    self.assertEqual(voices_data["default_speed"], 1.2)

                preview_req = urllib.request.Request(
                    f"{base_url}/api/preview-tts",
                    data=json.dumps({"text": "Hello from preview.", "voice": "af_heart"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(preview_req, timeout=30) as resp:
                    self.assertEqual(resp.status, 200)
                    preview_data = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(preview_data["ok"])
                    self.assertTrue(preview_data["audio_url"].startswith("/api/media/preview/"))
                    self.assertGreater(preview_data["duration_seconds"], 0.3)

                png_b64 = base64.b64encode(make_solid_png(160, 120, (20, 160, 110))).decode("ascii")
                render_req = urllib.request.Request(
                    f"{base_url}/api/render-video",
                    data=json.dumps(
                        {
                            "image_data_url": f"data:image/png;base64,{png_b64}",
                            "image_filename": "demo.png",
                            "text": "Short render verification test.",
                            "voice": "af_heart",
                            "resolution": "twitter_auto",
                            "output_name": "unit_http_clip",
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(render_req, timeout=60) as resp:
                    self.assertEqual(resp.status, 200)
                    render_data = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(render_data["ok"])
                    self.assertEqual(render_data["filename"], "unit_http_clip.mp4")
                    self.assertEqual(render_data["width"], 160)
                    self.assertEqual(render_data["height"], 160)

                with urllib.request.urlopen(f"{base_url}/api/outputs", timeout=10) as resp:
                    self.assertEqual(resp.status, 200)
                    outputs_data = json.loads(resp.read().decode("utf-8"))
                    names = [item["filename"] for item in outputs_data["outputs"]]
                    self.assertIn("unit_http_clip.mp4", names)

                range_req = urllib.request.Request(
                    f"{base_url}{render_data['video_url']}",
                    headers={"Range": "bytes=0-1023"},
                    method="GET",
                )
                with urllib.request.urlopen(range_req, timeout=10) as resp:
                    self.assertEqual(resp.status, 206)
                    chunk = resp.read()
                    self.assertEqual(len(chunk), 1024)
                    self.assertIn("bytes 0-1023/", resp.headers.get("Content-Range", ""))
            finally:
                httpd.shutdown()
                httpd.server_close()


if __name__ == "__main__":
    unittest.main()
