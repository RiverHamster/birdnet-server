# Design

## Overview
`birdnet-server` is a small HTTP ingest service for field recorders.

- The HTTP process receives multipart uploads.
- Upload files are validated and saved to disk.
- Recognition tasks are sent to a dedicated BirdNET worker process through an in-memory queue.
- The worker writes recognition output to CSV files in the result directory.

The API returns an immediate ACK and does not block on recognition completion.

## Components

### 1) HTTP server (`server.py`)
Uses FastAPI + Uvicorn.

Responsibilities:
- Parse and validate multipart fields: `file`, `timestamp`, `client_name`.
- Enforce timestamp format (`YYYYMMDD-HHMMSS`) and safe client name pattern.
- Persist uploaded audio under `--sound-path`.
- Enqueue a `RecognitionTask` to the worker queue.
- Return immediate JSON status.

### 2) Recognition worker process (`server.py`)
Uses Python `multiprocessing.Process`.

Responsibilities:
- Load BirdNET model once at startup.
- Read tasks from a bounded `multiprocessing.Queue`.
- Run `predict(audio_path, custom_species_list=...)`.
- Save predictions to CSV under `--result-path`.
- Log task success/failure.

### 3) Watchdog launcher (`scripts/launch-server.sh`)
Process supervisor script.

Responsibilities:
- Start the server with configured paths and host/port.
- Redirect stdout/stderr to log files in `LOG_DIR`.
- Restart after crashes with configurable delay (`RESTART_DELAY_SEC`).

## Data flow
1. Recorder client sends `POST /upload` multipart request.
2. Server validates metadata and writes audio file.
3. Server enqueues a recognition task and responds `200` with ACK JSON.
4. Worker consumes task, runs BirdNET inference, writes CSV.
5. Result is available in `--result-path`; no callback/polling endpoint is required.

## Error handling and resilience
- Invalid form fields return `400`.
- Queue saturation returns `503`.
- Storage/internals return `500`.
- Worker catches inference errors and logs them without crashing the HTTP server.
- Signal handling requests worker shutdown gracefully.
- External watchdog restarts the server after unexpected exits.

## Configuration
Runtime flags:
- `--host`
- `--port`
- `--sound-path`
- `--result-path`
- `--species-list-path` (optional)
- `--queue-size`

Watchdog environment variables:
- `HOST`, `PORT`
- `SOUND_PATH`, `RESULT_PATH`
- `SPECIES_LIST_PATH`
- `LOG_DIR`
- `RESTART_DELAY_SEC`
