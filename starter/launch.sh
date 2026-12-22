#!/bin/bash
# Runtime phase: never installs packages or pulls models.
set -euo pipefail
cd "$(dirname "$0")"
exec python3 run.py launch "$@"
