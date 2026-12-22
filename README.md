# Local LLM Assistant Lab

Experiments with small Ollama models on Apple Silicon Macs. The assistant test
harness sends synthetic prompts to a loopback Ollama endpoint and checks the
actions a model requests through a recording MCP server. The included cases
cover dates, calendar conflicts and verbatim journal capture.

The MCP server records simulated calendar and reminder actions and writes
synthetic journal entries to a temporary directory. It has no native calendar
or vault connection. Run logs and model traces stay local.

## Get the code

```sh
git clone https://github.com/Parimal7/local-llm-assistant-lab.git
cd local-llm-assistant-lab
```

## Setup on macOS

Install Python 3 and Ollama using [Homebrew](https://brew.sh/) or the official
[Ollama macOS installer](https://ollama.com/download/mac):

```sh
brew install python@3.12 ollama
```

No Python packages or API keys are needed for the experiment. If Ollama isn't
already running, start it in a separate terminal on loopback:

```sh
OLLAMA_HOST=127.0.0.1:11434 ollama serve
```

From the repository root, download one model and try a single case:

```sh
ollama pull qwen3.5:2b-q4_K_M
python3.12 assistant_tasks/tasks.py run --size 2b --run-name first-run --only dated-reminder
```

Omit `--only` for the full suite. Use a new run name each time. To try the 4B
model, pull `qwen3.5:4b-q4_K_M` and pass `--size 4b`. The harness monitors macOS
memory pressure and swap, enforces a run timeout, and requests that Ollama
unload the model after a case.

## Optional Codex CLI starter

`starter/` contains a separate local-inference launcher. Read
`starter/setup.sh` before running it. It installs missing Homebrew dependencies,
installs a pinned Codex CLI into a dedicated runtime folder, and downloads an
Ollama model for initial setup. The launcher reuses that runtime folder.

```sh
cd starter
bash setup.sh 2b
bash launch.sh
python3 -m unittest -v test_run.py
```

The unit tests cover configuration and memory guard decisions and can run
without starting the model. The starter uses separate settings and a local
inference endpoint. It relies on the host's command sandbox and approval
settings. Use a disposable VM if you need stronger filesystem or network
isolation for agent-controlled commands.
