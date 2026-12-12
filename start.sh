#!/bin/sh
set -eu

PROJECT_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
PROJECT_PYTHON="$PROJECT_ROOT/.venv/bin/python"
cd "$PROJECT_ROOT"

repair_message() {
    cat >&2 <<'HELP'
请在 DataPilot 项目根目录初始化或修复产品环境：
UV_CACHE_DIR="$PWD/.uv-cache" UV_PROJECT_ENVIRONMENT="$PWD/.venv" uv sync --locked --offline --extra ui --extra api --extra xlsx
如离线缓存不足，请先检查缺失软件包，再经授权联网补齐。
HELP
}

if [ "$#" -ne 0 ]; then
    echo "用法：./start.sh（默认仅监听 127.0.0.1:8501）" >&2
    exit 2
fi
if [ ! -x "$PROJECT_PYTHON" ]; then
    echo "缺少可用的项目解释器 .venv/bin/python。" >&2
    repair_message
    exit 1
fi

# Child workers must inherit the project's environment, including when the shell
# was opened inside a different Python environment.
unset PYTHONHOME PYTHONPATH PYTHONUSERBASE
export VIRTUAL_ENV="$PROJECT_ROOT/.venv"
PATH="$VIRTUAL_ENV/bin:$PATH"
export PATH

if ! "$PROJECT_PYTHON" -I - "$PROJECT_ROOT" <<'PY'
import importlib
import sys
from pathlib import Path

root = Path(sys.argv[1])
expected_version = (root / ".python-version").read_text().strip()
if Path(sys.prefix).resolve() != (root / ".venv").resolve():
    print("项目解释器没有绑定到当前 .venv。", file=sys.stderr)
    raise SystemExit(1)
if ".".join(map(str, sys.version_info[:3])) != expected_version:
    print(f"项目需要 Python {expected_version}。", file=sys.stderr)
    raise SystemExit(1)
for name in (
    "streamlit", "numpy", "pandas", "pyarrow", "plotly", "fastapi",
    "uvicorn", "openpyxl", "defusedxml", "duckdb", "langgraph",
    "sqlglot", "openai", "pydantic", "datapilot",
):
    try:
        module = importlib.import_module(name)
        if name != "datapilot" and module.__file__:
            Path(module.__file__).resolve().relative_to(Path(sys.prefix).resolve())
    except Exception:
        print(f"项目依赖 {name} 缺失、损坏或来源异常。", file=sys.stderr)
        raise SystemExit(1) from None
print(f"DataPilot 使用项目 Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")
PY
then
    repair_message
    exit 1
fi

exec "$PROJECT_PYTHON" -I -m streamlit run "$PROJECT_ROOT/app/streamlit_app.py"     --server.address 127.0.0.1     --server.port 8501     --server.headless true     --browser.gatherUsageStats false
