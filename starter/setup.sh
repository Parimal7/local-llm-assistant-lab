#!/bin/bash
# Online installation phase. Read this file before running it.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
size="${1:-4b}"
case "$size" in 2b|4b) ;; *) echo 'Usage: bash setup.sh [2b|4b]' >&2; exit 2;; esac
if [[ "$(uname -s)" != Darwin || "$(uname -m)" != arm64 ]]; then
  echo 'This starter currently supports Apple Silicon Macs only.' >&2; exit 1
fi
if ! command -v brew >/dev/null; then
  echo 'Install Homebrew first: https://brew.sh then rerun this script.' >&2; exit 1
fi
for dependency in ollama node npm python3; do
  if ! command -v "$dependency" >/dev/null; then
    formula="$dependency"
    [[ "$dependency" != python3 ]] || formula=python
    [[ "$dependency" != npm ]] || formula=node
    brew install "$formula"
  fi
done
state="${LOCAL_LLM_HOME:-$HOME/Library/Application Support/privacy-first-llm}"
mkdir -p "$state/cli"
export CODEX_HOME="$state/codex-home"
# Keep the CLI separate from any existing global Codex installation.
if [[ ! -x "$state/cli/node_modules/.bin/codex" ]] || \
   [[ "$("$state/cli/node_modules/.bin/codex" --version)" != 'codex-cli 0.163.0' ]]; then
  npm install --prefix "$state/cli" --no-audit --no-fund @openai/codex@0.163.0
fi
export OLLAMA_HOST=127.0.0.1:11434
if ! curl --noproxy '*' --silent --fail --max-time 2 http://127.0.0.1:11434/api/version >/dev/null; then
  echo 'Starting Ollama on localhost; server log stays in the private runtime folder.'
  nohup env OLLAMA_HOST=127.0.0.1:11434 OLLAMA_CONTEXT_LENGTH=8192 \
    OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 \
    ollama serve >"$state/ollama-server.log" 2>&1 </dev/null &
  ready=false
  for attempt in {1..30}; do
    if curl --noproxy '*' --silent --fail --max-time 2 http://127.0.0.1:11434/api/version >/dev/null; then
      ready=true; break
    fi
    sleep 1
  done
  if [[ "$ready" != true ]]; then
    echo "Ollama did not start. Inspect $state/ollama-server.log" >&2; exit 1
  fi
fi
ollama pull "qwen3.5:$size-q4_K_M"
python3 run.py configure --size "$size"
ollama create "privacy-qwen35-$size:8k" -f "$state/Modelfile"
python3 run.py record
echo 'Setup complete. Run: bash launch.sh'
echo 'After verifying setup, disconnect Wi-Fi/Ethernet and run the same command to test offline.'
