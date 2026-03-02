# API Contract

## Endpoint

### `POST /upload`
Accepts audio uploads as `multipart/form-data`.

## Request

### Form fields
- `file` (required): uploaded audio file.
- `timestamp` (required): string in format `YYYYMMDD-HHMMSS`.
- `client_name` (required): recorder identifier matching regex `^[A-Za-z0-9_.-]{1,64}$`.

### Example (curl)
```bash
curl -X POST "$SERVER_URL/upload" \
  -F "file=@/path/to/sound.wav" \
  -F "timestamp=20260302-153000" \
  -F "client_name=recorder-a"
```

## Response

### Success: `200 OK`
Immediate ACK only (recognition result is not returned inline).

```json
{
  "status": "accepted",
  "timestamp": "20260302-153000",
  "client_name": "recorder-a"
}
```

### Validation errors: `400 Bad Request`
Returned when required fields are missing/invalid, or upload size exceeds server limit.

Example:
```json
{
  "detail": "timestamp must match YYYYMMDD-HHMMSS"
}
```

### Queue overload: `503 Service Unavailable`
Returned when the recognition queue is full and cannot accept new tasks.

Example:
```json
{
  "detail": "recognition queue is full"
}
```

### Internal/storage errors: `500 Internal Server Error`
Returned when file persistence or unexpected server internals fail.

Example:
```json
{
  "detail": "failed to store upload"
}
```

## Processing semantics
- Audio is saved under the configured `--sound-path`.
- Recognition runs asynchronously in a dedicated BirdNET worker process.
- Prediction CSV is written to `--result-path`.
- File naming uses upload metadata (`timestamp` + `client_name`) with collision-safe suffixes.
