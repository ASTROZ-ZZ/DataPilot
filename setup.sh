#!/bin/sh
set -eu

PROJECT_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
VENV_DIR="$PROJECT_ROOT/.venv"
PYTHON_VERSION_FILE="$PROJECT_ROOT/.python-version"
cd "$PROJECT_ROOT"

usage() {
    cat <<'HELP'
Usage: ./setup.sh [--offline] [--dev]

Initialize an isolated project virtual environment (.venv) for DataPilot from uv.lock:
  --offline   Use existing local uv cache only (no network downloads)
  --dev       Also install development tools (pytest, ruff, httpx)
  -h, --help  Show this help message
HELP
}

OFFLINE_FLAG=""
DEV_FLAG="--no-dev"

while [ "$#" -gt 0 ]; do
    case "$1" in
        --offline)
            OFFLINE_FLAG="--offline"
            ;;
        --dev)
            DEV_FLAG=""
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Error: Unknown option '$1'." >&2
            usage >&2
            exit 2
            ;;
    esac
    shift
done

if ! command -v uv >/dev/null 2>&1; then
    cat >&2 <<'NO_UV'
Error: 'uv' is required to initialize DataPilot's locked Python environment,
but it was not found on PATH.

Install uv first (does not modify system Python or Anaconda):
  macOS / Linux:  curl -LsSf https://astral.sh/uv/install.sh | sh
  Homebrew:       brew install uv

Then re-run:
  ./setup.sh
NO_UV
    exit 1
fi

if [ ! -f "$PYTHON_VERSION_FILE" ] || [ ! -f "$PROJECT_ROOT/uv.lock" ]; then
    echo "Error: Missing .python-version or uv.lock in project root ($PROJECT_ROOT)." >&2
    exit 1
fi

EXPECTED_PYTHON=$(tr -d '[:space:]' < "$PYTHON_VERSION_FILE")

# Isolate from any active Conda/Anaconda or external Python environment variables
unset PYTHONHOME PYTHONPATH PYTHONUSERBASE CONDA_PREFIX VIRTUAL_ENV

echo "==> [1/4] Checking isolated Python $EXPECTED_PYTHON via uv..."
if ! uv python find "$EXPECTED_PYTHON" >/dev/null 2>&1; then
    if [ -n "$OFFLINE_FLAG" ]; then
        cat >&2 <<EOF
Error: Python $EXPECTED_PYTHON is not available locally and --offline was specified.
Run './setup.sh' with network access once (or run 'uv python install $EXPECTED_PYTHON --no-bin')
so uv can download a standalone Python $EXPECTED_PYTHON build without touching system Python.
EOF
        exit 1
    fi
    echo "    Installing standalone Python $EXPECTED_PYTHON into uv's local store..."
    if ! uv python install "$EXPECTED_PYTHON" --no-bin; then
        echo "Error: Failed to install Python $EXPECTED_PYTHON via uv. Check network connectivity." >&2
        exit 1
    fi
fi

echo "==> [2/4] Syncing locked dependencies into project .venv (ui + api + xlsx)..."
set -- --locked --python "$EXPECTED_PYTHON" --extra ui --extra api --extra xlsx
if [ -n "$DEV_FLAG" ]; then
    set -- "$@" "$DEV_FLAG"
fi
if [ -n "$OFFLINE_FLAG" ]; then
    set -- "$@" "$OFFLINE_FLAG"
fi

if ! UV_PROJECT_ENVIRONMENT="$VENV_DIR" uv sync "$@"; then
    cat >&2 <<'SYNC_FAIL'
Error: Dependency installation failed.
- If you ran with --offline, ensure UV_CACHE_DIR points to a populated uv cache or omit --offline.
- If you are behind a corporate proxy/firewall, check HTTPS access to pypi.org.
SYNC_FAIL
    exit 1
fi

echo "==> [3/4] Preparing local workspace directory..."
mkdir -p "$PROJECT_ROOT/data/studio"
chmod 700 "$PROJECT_ROOT/data/studio" 2>/dev/null || true

echo "==> [4/4] Verifying isolated .venv runtime & required modules..."
"$VENV_DIR/bin/python" -I - "$PROJECT_ROOT" <<'PY'
import importlib
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
expected = (root / ".python-version").read_text().strip()
actual = ".".join(map(str, sys.version_info[:3]))
if Path(sys.prefix).resolve() != (root / ".venv").resolve():
    raise SystemExit("Verification failed: interpreter is not bound to project .venv.")
if actual != expected:
    raise SystemExit(f"Verification failed: expected Python {expected}, got {actual}.")

required = (
    "streamlit", "numpy", "pandas", "pyarrow", "plotly", "fastapi",
    "uvicorn", "openpyxl", "defusedxml", "duckdb", "langgraph",
    "sqlglot", "openai", "pydantic", "datapilot",
)
for mod_name in required:
    mod = importlib.import_module(mod_name)
    if mod_name != "datapilot" and getattr(mod, "__file__", None):
        Path(mod.__file__).resolve().relative_to(Path(sys.prefix).resolve())

print(f"    Verified DataPilot in .venv (Python {actual}, {len(required)} core modules OK).")
PY

cat <<'DONE'

DataPilot initialization complete!

Next steps:
  1. Start the application:
       ./start.sh
  2. Open in your browser:
       http://127.0.0.1:8501
  3. Optional AI model configuration:
       - Configure DeepSeek or an OpenAI-Compatible API directly in the web UI
         under "Model Settings" (stored locally with 0600 permissions), OR
       - Copy .env.example to .env and fill in DEEPSEEK_API_KEY.
       - Without an API key, DataPilot works out-of-the-box in zero-egress
         Local Deterministic Analytics mode.
  4. Try a quick upload with the bundled sample CSV:
       examples/ecommerce_orders_sample.csv
DONE
