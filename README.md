# Image TTS Video Studio

Turn any still image and text script into a narrated MP4 video using **Kokoro ONNX** CPU text-to-speech (the same local TTS engine used in `tts reader`) and **FFmpeg**.

- **Zero GPU required for TTS:** Runs Kokoro ONNX on CPU.
- **Twitter/X-ready aspect ratios without shrinking:** Output videos conform to Twitter/X standards (`16:9`, `1:1`, or `9:16`) by **padding** with black bars—your source image is never downscaled or cropped.
- **1.2x default reading speed:** Tuned for crisp narration out of the box (adjustable from `0.7x`–`2.0x` in the UI or `0.5x`–`2.5x` via CLI/API).
- **Two ways to use:** Local Web Studio UI (`server.py` / `start.ps1`) and headless CLI (`cli.py`).

> **Setting up with an AI coding agent?** Point your agent to [AGENT_INSTALL.md](AGENT_INSTALL.md) for step-by-step automated setup and verification instructions.

---

## Requirements

- **Python 3.12** (3.11–3.12 recommended)
- **FFmpeg & FFprobe** with `libx264` and `aac` support (on `PATH` or at `C:\ffmpeg\bin\`)
- **Kokoro ONNX models** (`kokoro-v1.0.onnx` and `voices-v1.0.bin`, ~353 MB total):
  - Automatically reused if already present in `KOKORO_MODEL_DIR`, `./models/kokoro`, `%LOCALAPPDATA%\TalkTalk\models\kokoro`, or `../tts reader/models/kokoro`.
  - Automatically downloaded into `./models/kokoro` on first run if not found locally.

---

## Installation

### 1. Install FFmpeg (if not already installed)
```powershell
winget install Gyan.FFmpeg
```
*(Open a new terminal afterward so `ffmpeg` and `ffprobe` appear on `PATH`.)*

### 2. Create a virtual environment and install dependencies
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

*(Note: `.\start.ps1` will also automatically create `.venv` and install `requirements.txt` if `.venv` does not exist yet.)*

### 3. Verify installation (optional)
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

---

## Usage: Web Studio UI

Start the local studio server (this loads Kokoro and opens `http://127.0.0.1:8765` in your default browser):

```powershell
.\start.ps1
```

Or run Python directly:

```powershell
.\.venv\Scripts\python.exe server.py
```

### Server Options
| Flag | Default | Description |
| :--- | :--- | :--- |
| `--host` | `127.0.0.1` | Host interface to bind |
| `--port` | `8765` | Port to listen on |
| `--no-browser` | `False` | Start the server without auto-opening a browser tab |

### Workflow in the Web UI
1. **Add an image:** Drag and drop an image, click the dropzone to browse, or press `Ctrl+V` to paste from your clipboard (`png`, `jpg`, `webp`, `bmp`, `gif`).
2. **Enter narration text:** Type or paste your script. Live character, word, and estimated duration stats update as you type.
3. **Configure voice & video settings:**
   - **Voice:** Choose from Kokoro voices grouped by accent/language (default: `af_heart`).
   - **Speed:** Adjust between `0.70x` and `2.00x` (default: `1.20x`).
   - **Twitter Aspect Ratio (No Shrink):** Choose `twitter_auto` *(default)*, `twitter_16_9`, `twitter_1_1`, or `twitter_9_16`.
   - **Start / End Silence:** Lead-in and tail silence in seconds (defaults: `0.25s` start, `0.50s` end).
   - **Output Filename (optional):** Defaults to the uploaded image's filename.
4. **Preview or Render:**
   - Click **Preview Audio** to listen to the synthesized speech before rendering video.
   - Click **Generate Video** to render the MP4 into `./output/`, play it inline, or download it.
5. **Recent Videos:** Previously rendered MP4s appear at the bottom with **Play** and **Download** buttons, plus an **Open Output Folder** button in the header.

---

## Usage: Command-Line Interface (CLI)

Generate videos directly from the terminal or scripts without starting the web server:

```powershell
# Basic usage (uses default af_heart voice, 1.2x speed, twitter_auto aspect ratio)
.\.venv\Scripts\python.exe cli.py --image .\photo.png --text "Hello world from Kokoro TTS."

# Read narration from a text file and specify output path + portrait 9:16 padding
.\.venv\Scripts\python.exe cli.py `
  --image .\poster.jpg `
  --text-file .\script.txt `
  --voice bf_emma `
  --speed 1.2 `
  --resolution twitter_9_16 `
  --output .\output\poster_narrated.mp4
```

### CLI Options
| Flag | Default | Description |
| :--- | :--- | :--- |
| `--image` | *(required)* | Path to source image (`png`, `jpg`, `webp`, `bmp`, `gif`) |
| `--text` | *(required unless `--text-file`)* | Inline text string to speak |
| `--text-file` | *(required unless `--text`)* | Path to a UTF-8 text file to speak |
| `--output` | `./output/<image_stem>_tts.mp4` | Destination MP4 file path |
| `--voice` | `af_heart` | Kokoro voice ID |
| `--speed` | `1.2` | Speech speed multiplier (`0.5`–`2.5`) |
| `--resolution` | `twitter_auto` | Aspect ratio preset: `twitter_auto`, `twitter_16_9`, `twitter_1_1`, `twitter_9_16` |
| `--pad-start` | `0.25` | Leading silence in seconds |
| `--pad-end` | `0.5` | Trailing silence in seconds |

---

## Twitter/X Output Video Standards

Every rendered MP4 follows Twitter/X technical recommendations while preserving 100% of your source image's original pixels:

- **Container & Codecs:** MP4 (`+faststart`), H.264 (`libx264`, `yuv420p`, `-tune stillimage`), AAC-LC audio (`192k`, mono), `30 fps`.
- **Pad-Only Aspect Ratio Presets (Never Shrinks):**
  - `twitter_auto` *(default)*: Picks whichever of **16:9**, **1:1**, or **9:16** requires the least black-bar padding around your image.
  - `twitter_16_9`: Pads to **16:9** landscape.
  - `twitter_1_1`: Pads to **1:1** square.
  - `twitter_9_16`: Pads to **9:16** vertical/portrait.
- Minimum output dimensions are clamped up to even integers `>= 32×32`.

---

## Project Structure

- `server.py` — Local HTTP studio server and REST/media API
- `cli.py` — Command-line video generator
- `tts_engine.py` — Kokoro ONNX model discovery/download and WAV synthesis
- `text_chunker.py` — Text normalization and sentence/clause chunking
- `video_builder.py` — FFprobe inspection, non-shrinking Twitter canvas math, and FFmpeg muxing
- `static/` — Web UI (`index.html`, `styles.css`, `app.js`)
- `tests/test_core.py` — Unit and integration test suite
- `AGENT_INSTALL.md` — Agent-oriented installation and verification guide
