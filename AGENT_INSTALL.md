# Agent Installation Guide (`AGENT_INSTALL.md`)

> **Audience:** AI coding agents and automated setup assistants installing **Image TTS Video Studio** on a fresh machine.
> **Primary OS:** Windows (PowerShell). Concise macOS/Linux equivalents are included where commands differ.

---

## 1. Goal

Prepare the workspace so that:
1. A Python virtual environment (`.venv`) has `kokoro-onnx>=0.6.1` and `numpy>=2.0.0` installed.
2. `ffmpeg` and `ffprobe` (with `libx264` and `aac` encoders) are reachable by `video_builder.py`.
3. Kokoro ONNX model files (`kokoro-v1.0.onnx` and `voices-v1.0.bin`) are available locally.
4. All 7 unit & integration tests pass and the server health endpoint reports `ok: true`.

---

## 2. Environment Pre-Checks

Run these read-only checks first to see what is already installed:

### Windows (PowerShell)
```powershell
python --version
ffmpeg -version | Select-Object -First 3
ffprobe -version | Select-Object -First 2
```

### macOS / Linux (Bash)
```bash
python3 --version
ffmpeg -version | head -n 3
ffprobe -version | head -n 2
```

### Requirements to Verify
- **Python:** **3.11 or 3.12** recommended (3.12 is verified; `onnxruntime` wheels may lag on brand-new Python releases such as 3.13+).
- **FFmpeg & FFprobe:** Must include `libx264` and `aac`. Check with:
  ```powershell
  ffmpeg -encoders | Select-String -Pattern "libx264|aac"
  ```
- **Disk Space:** Ensure at least **~600 MB free** (~150–200 MB for `.venv` packages + ~354 MB for Kokoro ONNX models).

---

## 3. Dependency Installation

### Step A: Install FFmpeg (if missing)
`video_builder.py` searches `PATH` first, then falls back to `C:\ffmpeg\bin\ffmpeg.exe` and `C:\ffmpeg\bin\ffprobe.exe`.

- **Windows:**
  ```powershell
  winget install Gyan.FFmpeg
  ```
  If `winget` just installed FFmpeg, open a new shell or refresh `PATH` in the current PowerShell session:
  ```powershell
  $env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")
  ```
- **macOS:** `brew install ffmpeg`
- **Debian/Ubuntu:** `sudo apt update && sudo apt install -y ffmpeg`

### Step B: Create Virtual Environment & Install Python Packages
From the repository root:

- **Windows (PowerShell):**
  ```powershell
  python -m venv .venv
  .\.venv\Scripts\python.exe -m pip install --upgrade pip
  .\.venv\Scripts\python.exe -m pip install -r requirements.txt
  ```
- **macOS / Linux:**
  ```bash
  python3 -m venv .venv
  ./.venv/bin/python -m pip install --upgrade pip
  ./.venv/bin/python -m pip install -r requirements.txt
  ```

`requirements.txt` installs:
- `kokoro-onnx>=0.6.1` (pulls `onnxruntime`, `espeakng-loader`, `phonemizer`)
- `numpy>=2.0.0`

---

## 4. Kokoro ONNX Model Setup (~353 MB)

`tts_engine.py` (`find_or_download_kokoro_models`) searches for `kokoro-v1.0.onnx` (~325 MB) and `voices-v1.0.bin` (~28 MB) in this exact order:
1. Explicit `model_dir` argument (if passed)
2. `KOKORO_MODEL_DIR` environment variable (if set)
3. `./models/kokoro/` (inside this project)
4. `%LOCALAPPDATA%\TalkTalk\models\kokoro` (Windows TalkTalk cache)
5. `../tts reader/models/kokoro` (sibling TalkTalk repo, if present)

If neither file pair is found locally, `tts_engine.py` downloads them automatically from `github.com/thewh1teagle/kokoro-onnx` releases into `./models/kokoro/`.

**Recommended for agents:** Pre-verify or pre-fetch the models before starting the server so the first HTTP request does not wait on a 353 MB download:

```powershell
.\.venv\Scripts\python.exe -c "from tts_engine import find_or_download_kokoro_models; print(find_or_download_kokoro_models())"
```

---

## 5. Verification Checklist

Run these commands from the repository root and confirm every check passes before reporting completion:

1. **Run the test suite (7 tests):**
   ```powershell
   .\.venv\Scripts\python.exe -m unittest discover -s tests -v
   ```
   Expected result: `Ran 7 tests ... OK` (covers text chunking, voice language inference, non-shrinking Twitter canvas math, odd-dimension PNG + Kokoro + FFmpeg muxing, and HTTP `/api/health`, `/api/voices`, `/api/preview-tts`, `/api/render-video`, `/api/outputs`, and byte-range streaming).

2. **Optional — Smoke-test the HTTP server without opening a browser:**
   Start `server.py --no-browser` in the background (or another shell) and query `/api/health`:
   ```powershell
   .\.venv\Scripts\python.exe server.py --no-browser --port 8765
   ```
   In another shell:
   ```powershell
   Invoke-RestMethod http://127.0.0.1:8765/api/health
   ```
   Expected fields: `ok: True`, `ffmpeg_available: True`, `voices_count` > 0 (54 with `voices-v1.0.bin`).

3. **Optional — Frontend JS syntax check (if Node.js is installed):**
   ```powershell
   node --check static\app.js
   ```

---

## 6. Common Pitfalls & Fixes

| Symptom | Cause | Fix |
| :--- | :--- | :--- |
| `pip install kokoro-onnx` fails to find `onnxruntime` wheel | Python version is too new (e.g. 3.13/3.14) or 32-bit Python | Recreate `.venv` with 64-bit Python 3.12 (`py -3.12 -m venv .venv`). |
| `FileNotFoundError: ffmpeg executable was not found` | FFmpeg not installed or current shell hasn't refreshed `PATH` | Install FFmpeg and refresh `PATH` (or place `ffmpeg.exe` + `ffprobe.exe` in `C:\ffmpeg\bin\`). |
| Interrupted model download / corrupt ONNX error | Partial download left `.part` or truncated file | Delete incomplete files in `./models/kokoro/` (including `*.part`) and rerun `find_or_download_kokoro_models()`. |
| `OSError: [WinError 10048]` on port `8765` | Another process is already bound to `127.0.0.1:8765` | Launch with `--port 8766` (or another free port). |
| `ffmpeg` fails with `Unknown encoder 'libx264'` | Minimal FFmpeg build without GPL `libx264` | Install standard `Gyan.FFmpeg` full/essentials build. |
