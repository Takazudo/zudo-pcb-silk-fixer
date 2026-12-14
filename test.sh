#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
image=kicad/kicad@sha256:18693567392b80da435f9fa952ce3a3e534c66eb5a6033f5b9c80aa3b19dd3ec
docker run --rm --platform linux/amd64 --cpus 2 --memory 3g --network none \
  --user "$(id -u):$(id -g)" -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 -e PYTHONPATH=/app \
  -v "$PWD:/app:ro" -w /app "$image" sh -ec 'python3 -m unittest discover -s tests -v; python3 tests/native.py'
