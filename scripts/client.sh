#!/bin/bash

set -euo pipefail

TIMESTAMP=$(date +%Y%m%d-%H%M%S)

SERVER_ARGS=(
    -F "file=@$FILE"
    -F "timestamp=$TIMESTAMP"
    -F "client_name=$CLIENT_NAME"
)

curl -X POST "$SERVER_URL/upload" ${SERVER_ARGS[@]}
