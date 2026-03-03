#!/usr/bin/env python3
"""HTTP ingest server for recorder uploads and background BirdNET recognition."""

from __future__ import annotations

import argparse
import atexit
import logging
import multiprocessing as mp
import queue
import re
import signal
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse

LOGGER = logging.getLogger("birdnet_server")
TIMESTAMP_PATTERN = re.compile(r"^\d{8}-\d{6}$")
CLIENT_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
MAX_FILE_SIZE_BYTES = 100 * 1024 * 1024
SHUTDOWN_SENTINEL = "__shutdown__"


@dataclass(frozen=True)
class ServerConfig:
    """Configuration values used by the HTTP server and recognition worker."""

    host: str
    port: int
    sound_path: Path
    result_path: Path
    species_list_path: Optional[Path]
    queue_size: int


@dataclass(frozen=True)
class UploadMeta:
    """Validated metadata received from the client upload form."""

    timestamp: str
    client_name: str


@dataclass(frozen=True)
class RecognitionTask:
    """A queued request for BirdNET recognition."""

    audio_path: Path
    result_path: Path
    timestamp: str
    client_name: str


def setup_logging() -> None:
    """Configure process logging format and level."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments for server runtime configuration."""
    parser = argparse.ArgumentParser(description="BirdNET upload server")
    parser.add_argument("-H", "--host", default="0.0.0.0", help="Bind host")
    parser.add_argument("-p", "--port", type=int, default=8080, help="Bind port")
    parser.add_argument(
        "--sound-path",
        required=True,
        help="Directory where uploaded audio files are stored",
    )
    parser.add_argument(
        "--result-path",
        required=True,
        help="Directory where recognition CSV files are stored",
    )
    parser.add_argument(
        "--species-list-path",
        default=None,
        help="Optional species list file path for BirdNET filtering",
    )
    parser.add_argument(
        "--queue-size",
        type=int,
        default=256,
        help="Maximum number of pending recognition tasks",
    )
    return parser.parse_args()


def build_config(args: argparse.Namespace) -> ServerConfig:
    """Build and validate immutable server configuration from parsed args."""
    if args.port < 1 or args.port > 65535:
        raise ValueError("port must be in range 1..65535")
    if args.queue_size < 1:
        raise ValueError("queue-size must be greater than 0")

    sound_path = Path(args.sound_path).expanduser().resolve()
    result_path = Path(args.result_path).expanduser().resolve()
    species_list_path: Optional[Path] = None

    if args.species_list_path:
        species_list_path = Path(args.species_list_path).expanduser().resolve()
        if not species_list_path.exists() or not species_list_path.is_file():
            raise ValueError(f"species list file not found: {species_list_path}")

    sound_path.mkdir(parents=True, exist_ok=True)
    result_path.mkdir(parents=True, exist_ok=True)

    return ServerConfig(
        host=args.host,
        port=args.port,
        sound_path=sound_path,
        result_path=result_path,
        species_list_path=species_list_path,
        queue_size=args.queue_size,
    )


def validate_upload_meta(timestamp: str, client_name: str) -> UploadMeta:
    """Validate and normalize upload metadata from multipart form fields."""
    normalized_timestamp = timestamp.strip()
    normalized_client_name = client_name.strip()

    if not normalized_timestamp:
        raise ValueError("timestamp is required")
    if not TIMESTAMP_PATTERN.match(normalized_timestamp):
        raise ValueError("timestamp must match YYYYMMDD-HHMMSS")

    if not normalized_client_name:
        raise ValueError("client_name is required")
    if not CLIENT_NAME_PATTERN.match(normalized_client_name):
        raise ValueError(
            "client_name must contain only letters, digits, underscore, dot, or dash"
        )

    return UploadMeta(
        timestamp=normalized_timestamp,
        client_name=normalized_client_name,
    )


def derive_extension(filename: Optional[str]) -> str:
    """Return a safe extension for persisted uploads from an optional filename."""
    if not filename:
        return ".bin"
    suffix = Path(filename).suffix.lower()
    if not suffix or len(suffix) > 10:
        return ".bin"
    return suffix


def unique_file_path(base_dir: Path, stem: str, extension: str) -> Path:
    """Build a non-colliding path using a monotonic integer suffix if needed."""
    candidate = base_dir / f"{stem}{extension}"
    if not candidate.exists():
        return candidate
    sequence = 1
    while True:
        candidate = base_dir / f"{stem}-{sequence}{extension}"
        if not candidate.exists():
            return candidate
        sequence += 1


def save_upload_file(upload: UploadFile, destination: Path) -> None:
    """Write uploaded file content to destination with size limit checks."""
    bytes_written = 0
    chunk_size = 1024 * 1024

    with destination.open("wb") as output_file:
        while True:
            chunk = upload.file.read(chunk_size)
            if not chunk:
                break
            bytes_written += len(chunk)
            if bytes_written > MAX_FILE_SIZE_BYTES:
                raise ValueError(
                    f"uploaded file too large; max {MAX_FILE_SIZE_BYTES} bytes"
                )
            output_file.write(chunk)


def birdnet_worker(
    task_queue: mp.Queue[RecognitionTask | str],
    species_list_path: Optional[Path],
) -> None:
    """Load BirdNET once and process recognition tasks from the shared queue."""
    setup_logging()
    LOGGER.info("birdnet worker starting")

    try:
        import birdnet  # type: ignore
    except Exception:
        LOGGER.exception("failed to import birdnet; worker exiting")
        return

    try:
        model = birdnet.load("acoustic", "2.4", "tf")
    except Exception:
        LOGGER.exception("failed to load birdnet model; worker exiting")
        return

    while True:
        try:
            message = task_queue.get()
        except (EOFError, OSError):
            LOGGER.error("task queue closed unexpectedly; worker exiting")
            return

        LOGGER.info("[worker] received message from task queue: %s", type(message))

        if isinstance(message, str) and message == SHUTDOWN_SENTINEL:
            LOGGER.info("birdnet worker received shutdown signal")
            return

        if not isinstance(message, RecognitionTask):
            LOGGER.error("received unexpected task payload type: %s", type(message))
            continue

        try:
            predictions = model.predict(
                str(message.audio_path),
                custom_species_list=(
                    str(species_list_path) if species_list_path is not None else None
                ),
            )
            predictions.to_csv(str(message.result_path))
            LOGGER.info(
                "recognition completed timestamp=%s client_name=%s result=%s",
                message.timestamp,
                message.client_name,
                message.result_path,
            )
        except Exception:
            LOGGER.exception(
                "recognition failed timestamp=%s client_name=%s audio=%s",
                message.timestamp,
                message.client_name,
                message.audio_path,
            )


def create_app(
    config: ServerConfig,
    task_queue: mp.Queue[RecognitionTask | str],
) -> FastAPI:
    """Create a FastAPI app for upload ingestion and task enqueueing."""
    app = FastAPI(title="birdnet-server")

    @app.get("/health")
    async def health() -> JSONResponse:
        """Expose a health probe endpoint for runtime checks."""
        return JSONResponse({"status": "ok"})

    @app.post("/upload")
    async def upload(
        file: UploadFile = File(...),
        timestamp: str = Form(...),
        client_name: str = Form(...),
    ) -> JSONResponse:
        """Validate upload, persist the file, and enqueue BirdNET recognition."""
        try:
            meta = validate_upload_meta(timestamp=timestamp, client_name=client_name)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

        extension = derive_extension(file.filename)
        stem = f"{meta.timestamp}_{meta.client_name}"
        audio_path = unique_file_path(config.sound_path, stem, extension)
        result_path = unique_file_path(config.result_path, stem, ".csv")

        try:
            save_upload_file(file, audio_path)
        except ValueError as error:
            if audio_path.exists():
                audio_path.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail=str(error)) from error
        except Exception as error:
            LOGGER.exception("failed to persist upload")
            if audio_path.exists():
                audio_path.unlink(missing_ok=True)
            raise HTTPException(
                status_code=500,
                detail="failed to store upload",
            ) from error
        finally:
            file.file.close()

        task = RecognitionTask(
            audio_path=audio_path,
            result_path=result_path,
            timestamp=meta.timestamp,
            client_name=meta.client_name,
        )
        try:
            LOGGER.info(
                (
                    "[server] enqueuing recognition task "
                    "timestamp=%s client_name=%s audio=%s"
                ),
                meta.timestamp,
                meta.client_name,
                audio_path,
            )
            task_queue.put_nowait(task)
        except queue.Full as error:
            LOGGER.error("task queue full; dropping upload task")
            audio_path.unlink(missing_ok=True)
            raise HTTPException(
                status_code=503,
                detail="recognition queue is full",
            ) from error

        return JSONResponse(
            {
                "status": "accepted",
                "timestamp": meta.timestamp,
                "client_name": meta.client_name,
            },
            status_code=200,
        )

    return app


def install_worker_signal_handlers(
    worker: mp.Process,
    task_queue: mp.Queue[RecognitionTask | str],
) -> None:
    """Install signal handlers to stop the worker process gracefully."""

    def _handle_signal(_signum: int, _frame: object) -> None:
        LOGGER.info("received termination signal; shutting down")
        graceful_shutdown(worker, task_queue)
        sys.exit(0)

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)


def graceful_shutdown(
    worker: mp.Process,
    task_queue: mp.Queue[RecognitionTask | str],
) -> None:
    """Request worker shutdown and force terminate if it does not exit in time."""
    if worker.is_alive():
        try:
            task_queue.put_nowait(SHUTDOWN_SENTINEL)
        except queue.Full:
            LOGGER.warning("queue full during shutdown; terminating worker")
            worker.terminate()
        worker.join(timeout=5)
        if worker.is_alive():
            LOGGER.warning("worker did not exit in time; terminating forcefully")
            worker.terminate()
            worker.join(timeout=5)


def main() -> None:
    """Run the HTTP server and BirdNET worker process."""
    setup_logging()

    try:
        config = build_config(parse_args())
    except ValueError as error:
        LOGGER.error("invalid configuration: %s", error)
        raise SystemExit(2) from error

    task_queue: mp.Queue[RecognitionTask | str] = mp.Queue(maxsize=config.queue_size)
    worker = mp.Process(
        target=birdnet_worker,
        args=(task_queue, config.species_list_path),
        name="birdnet-worker",
        daemon=False,
    )
    worker.start()
    LOGGER.info("birdnet worker started pid=%s", worker.pid)

    def _cleanup_worker() -> None:
        """Best-effort worker cleanup during interpreter shutdown."""
        graceful_shutdown(worker, task_queue)

    atexit.register(_cleanup_worker)

    try:
        install_worker_signal_handlers(worker, task_queue)
        app = create_app(config, task_queue)
        uvicorn.run(app, host=config.host, port=config.port, log_level="info")
    finally:
        try:
            atexit.unregister(_cleanup_worker)
        except (AttributeError, ValueError):
            LOGGER.debug("atexit cleanup unregister skipped")
        graceful_shutdown(worker, task_queue)
        try:
            task_queue.close()
            task_queue.join_thread()
        except (AttributeError, OSError):
            LOGGER.debug("queue close skipped")


if __name__ == "__main__":
    try:
        mp.set_start_method("spawn")
    except RuntimeError:
        pass
    main()
