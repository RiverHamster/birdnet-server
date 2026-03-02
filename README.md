# birdnet-server
A HTTP server that receives bird songs from clients and recognize the species using BirdNET.

## Requirements
- Python 3.10+
- `uv` (recommended) or `pip`

## Environment setup (uv)
```bash
uv sync
```

Run the server with the uv-managed environment:
```bash
uv run python server.py -p 8080 --sound-path ./sounds --result-path ./results \
	--species-list-path ./data/china_species_list.txt
```

## Environment setup (pip)
Install dependencies manually:
```bash
pip install fastapi uvicorn python-multipart birdnet
```

## Usage
Server
```bash
python server.py -p 8080 --sound-path ./sounds --result-path ./results \
	--species-list-path ./data/china_species_list.txt
```

When receiving a request, the server will run BirdNET in a separate process, and
save the sound file and recognition result (CSV) in a file named with the received
timestamp in the specified directories.

### API
`POST /upload` (multipart form data)
- `file`: uploaded sound file
- `timestamp`: format `YYYYMMDD-HHMMSS`
- `client_name`: recorder name (`[A-Za-z0-9_.-]`)

Response behavior:
- `200`: upload accepted and queued for recognition
- `4xx`: invalid request (missing/invalid fields, oversized file)
- `5xx`: server-side processing/storage error

Server returns immediate ACK JSON. Recognition result is not returned in response;
it is saved as a CSV file in `--result-path`.

`scripts/launch-server.sh` launches the server and BirdNET process, log stdout and
stderr, and acts as a watchdog to restart the processes on crash.

Watchdog usage:
```bash
chmod +x scripts/launch-server.sh
scripts/launch-server.sh
```

Optional environment variables for watchdog:
- `HOST` (default: `0.0.0.0`)
- `PORT` (default: `8080`)
- `SOUND_PATH` (default: `./sounds`)
- `RESULT_PATH` (default: `./results`)
- `SPECIES_LIST_PATH` (default: `./data/china_species_list.txt`)
- `LOG_DIR` (default: `./logs`)
- `RESTART_DELAY_SEC` (default: `3`)

Architecture notes: see `design.md`.
API contract: see `API.md`.

Example client: `scripts/client.sh`
