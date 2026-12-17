# Sentinel Vision Console

Sentinel Vision Console is a local-first perception stack for realtime and delayed camera intelligence. It ingests webcams, RTSP feeds, HTTP streams, and local video files, then applies modular preprocessing, detection, tracking, identity persistence, postprocessing, event generation, and optional predictive pattern learning without requiring a cloud backend.

Sentinel also serves as an early experimental foundation for broader local-first perception work, with strong alignment toward Epyk-3-style camera intelligence systems and exploratory relevance to Myne-2 spatial awareness experiments.

## Core capabilities

- live object and person detection from webcams, RTSP streams, HTTP feeds, and local video files
- unique per-object identity labels such as `person-001`
- re-identification memory when an object leaves and later re-enters frame
- delayed intelligence mode with rolling frame buffers and stabilized output
- modular preprocessing and postprocessing stages
- structured perception events stored locally
- optional local predictive arrival/departure and occupancy pattern estimation
- optional vision labeler hook you can fine-tune with QLoRA for semantic refinement
- React dashboard served directly by FastAPI
- helper scripts for exposing the dashboard over ngrok and tunneling SSH to the host

## Operating modes

Sentinel supports two operating styles per source:

1. `live_low_latency`
   - minimal delay
   - lighter preprocessing
   - configurable detector cadence
   - faster output with rougher identity decisions

2. `delayed_intelligence`
   - rolling 5-10 second buffer by default
   - stronger identity persistence and postprocessing
   - detector scheduling, score-weighted identity matching, event generation, and prediction hooks
   - stabilized delayed output assembled at configurable output FPS

## Architecture

- `backend/app/main.py`: FastAPI application, REST API, WebSocket dashboard stream, static frontend hosting
- `backend/app/source_manager.py`: source lifecycle, shared services, snapshot aggregation
- `backend/app/video.py`: source workers, frame buffering, scheduling, worker pipeline orchestration
- `backend/app/preprocess.py`: modular preprocessing before detection
- `backend/app/postprocess.py`: stable output assembler, smoothing, capped output emission
- `backend/app/identity.py`: weighted identity matching and persistence memory
- `backend/app/evolution.py`: lightweight evolutionary tuning of identity match weights
- `backend/app/events.py`: local structured event engine
- `backend/app/prediction.py`: opt-in local prediction engine for recurring activity patterns
- `backend/app/pipeline.py`: frame buffer and performance instrumentation helpers
- `frontend/`: dashboard
- `train/`: dataset preparation and QLoRA scripts for the optional vision labeler

## Runtime model split

The system still uses two model paths:

1. `YOLO + DeepSORT` for box detection and track continuity
2. `Mini labeler` for semantic refinement of cropped detections

The included QLoRA trainer fine-tunes the second path. If you later need new detector classes or better box geometry for a domain-specific ontology, add a detector fine-tuning workflow separately.

## Local-first privacy framing

Sentinel is designed for local processing, local event storage, and local prediction history by default. The predictive behavior module is intended for consent-based home and work automation scenarios where users explicitly choose to retain event history for expected-activity estimation. It is not positioned as a covert monitoring system.

## Setup

The repository already includes a local virtual environment at `.venv`. Use that interpreter directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Optional training stack:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-train.txt
```

No extra runtime dependencies were introduced beyond the existing Python stack. The new features are mostly implemented as optional modules around the current architecture.

## Run the stack

```powershell
.\scripts\run_backend.ps1
```

Open:

```text
http://127.0.0.1:8000
```

## Source types

- USB webcam: source type `camera`, camera index `0`
- RTSP feed: source type `rtsp`, URI like `rtsp://user:pass@host:554/stream`
- HTTP stream: source type `http`, URI to the stream endpoint
- Local file: source type `file`, absolute file path

## Source pipeline settings

Each source can now carry pipeline settings such as:

- processing mode
- delay seconds
- target output FPS
- max buffer seconds
- detector interval for live mode
- detector interval for delayed mode
- preprocessing enable/disable
- optional denoise / lighting normalization / ROI parameters
- debug overlay enable/disable

These settings are exposed through the source API payload and stored in `data/runtime/sources.json`.

## Runtime APIs

- `GET /api/dashboard`
- `GET /api/sources`
- `POST /api/sources`
- `PATCH /api/sources/{source_id}`
- `POST /api/sources/{source_id}/start`
- `POST /api/sources/{source_id}/stop`
- `DELETE /api/sources/{source_id}`
- `GET /api/identities`
- `GET /api/events`
- `GET /api/predictions`
- `GET /api/health`
- `WS /ws/dashboard`

## Remote dashboard access with ngrok

Expose the dashboard:

```powershell
.\scripts\start_ngrok_http.ps1
```

Expose SSH on the Windows host, after OpenSSH Server is installed and running:

```powershell
.\scripts\start_ngrok_ssh.ps1
```

An ngrok config template is included at `config/ngrok.example.yml`.

## Configuration

Sentinel supports environment variables and optional config files. If present, the app will read:

- `config/sentinel.json`
- `config/sentinel.yml`
- `config/sentinel.yaml`
- or a custom path from `SENTINEL_CONFIG_PATH`

Key settings include:

- default processing mode
- default delay seconds
- target output FPS
- detect interval for live and delayed modes
- inference width and height
- preprocessing enable/disable
- evolution optimizer enable/disable
- prediction engine enable/disable
- debug overlays enable/disable
- max buffer seconds
- event history limit

## QLoRA training flow

1. Build an instruction dataset from images and labels:

```powershell
.\.venv\Scripts\python.exe .\train\build_instruction_dataset.py --input .\data\labels.json --output .\data\labeler.jsonl
```

2. Fine-tune the labeler adapter:

```powershell
.\.venv\Scripts\python.exe .\train\train_vlm_qlora.py --dataset .\data\labeler.jsonl --output-dir .\artifacts\qlora-labeler
```

3. Set `SENTINEL_VLM_ADAPTER_PATH` and optionally `SENTINEL_VLM_ENABLED=true` before starting the backend.

## Windows training note

The runtime server is fine on Windows. QLoRA training itself is still more reliable on CUDA-backed Linux or WSL2 than native Windows for sustained work, even though the scripts are kept in-repo for convenience.

## Roadmap

- vector embedding identity memory
- multi-camera identity persistence
- synthetic-data robustness pipelines
- event-driven scene analytics
- predictive local automation
- lightweight edge deployment profiles

## Windows / PyCharm camera quick start

Use Python 3.12 (64-bit). Open the repository root in PyCharm and select
`.venv/Scripts/python.exe` as its interpreter after setup. From the root:

```bat
scripts\setup_windows.cmd cuda
scripts\run_backend.cmd
```

Omit `cuda` for a CPU-only install. CUDA requires a compatible NVIDIA driver.
The dashboard is at http://127.0.0.1:8000 and is intentionally loopback-only
by default; the API is not designed for unauthenticated internet exposure.
The React modules currently load from a public CDN, and first-use appearance
models may download from Hugging Face. Keep the optional VLM disabled initially.

### Creality Nebula / USB camera

Connect the USB camera and verify that Windows recognizes it as a camera.
Close other camera apps and enable desktop-app camera access in Windows settings.
Use an explicit index (often 0 for built-in, 1 for external; indices vary):

```bat
.venv\Scripts\python.exe scripts\probe_camera.py --index 1
```

The probe reports the actual resolution and capture backend without writing
images. If it fails, try another index or set `SENTINEL_CAMERA_BACKEND` to
`dshow` or `msmf` in the launching environment. The default automatically
tries DirectShow, Media Foundation, then OpenCV's default on Windows.

Add a Camera source in the dashboard with the confirmed index. Start with
live low-latency mode and a modest target FPS. The Nebula's 1080p capability
does not guarantee Windows driver compatibility; verify with the probe.
No camera is opened automatically by setup or by the probe unless you run it
with an explicit index. Runtime data and machine-specific settings stay local.
