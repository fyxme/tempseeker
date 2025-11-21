#!/bin/bash

# Command timeout
export TIMEOUT=60

# Ensure required API key is present
if [ -z "${OPENROUTER_API_KEY:-}" ]; then
  echo "Error: OPENROUTER_API_KEY is not set. Please export it before running this script." 1>&2
  exit 1
fi

# this might not be needed, sometimes it works sometimes not...
export DOCKER_HOST=unix:///run/user/$(id -u)/docker.sock

export OPENAI_API_KEY="$OPENROUTER_API_KEY"
export OPENAI_BASE_URL="https://openrouter.ai/api/v1"

# langfuse integration
if [[ -v "${USE_LANGFUSE}" && "${USE_LANGFUSE,,}" =~ ^(1|true|yes|y)$  ]]; then
    echo "[!] Using Langfuse for observability"
    export LANGFUSE_SECRET_KEY=sk-lf-3c0d944b-ecc7-44c9-bcbd-2300a4e4dea2
    export LANGFUSE_PUBLIC_KEY=pk-lf-756e2d93-505f-4209-83fe-dd2171f8d0a7
    export LANGFUSE_HOST="http://localhost:3000"
fi

python3 -m src.cli "$@"
