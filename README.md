# DataPilot — Verifiable AI Agent for Business Analytics

<p align="left">
  <strong>English</strong> | <a href="README_CN.md">简体中文</a> ·
  <a href="docs/PROJECT_GUIDE.md">User &amp; Reproduction Guide</a> ·
  <a href="docs/TECHNICAL_REPORT.md">Technical Report</a> ·
  <a href="docs/V1_ACCEPTANCE.md">V1.0 Acceptance Record</a>
</p>

<p align="left">
  <img src="https://img.shields.io/badge/Version-V1.0-37C99A" alt="V1.0" />
  <img src="https://img.shields.io/badge/Python-3.12.14-4DA3FF" alt="Python 3.12.14" />
  <img src="https://img.shields.io/badge/Engine-DuckDB%20%7C%20ClickHouse-8B7CFF" alt="DuckDB and ClickHouse" />
  <img src="https://img.shields.io/badge/Agent-LangGraph-FFB84D" alt="LangGraph" />
  <img src="https://img.shields.io/badge/Tests-383%20Automated-37C99A" alt="383 Automated Tests" />
  <img src="https://img.shields.io/badge/License-Apache--2.0-4DA3FF" alt="Apache-2.0 License" />
  <img src="https://img.shields.io/badge/Privacy-Offline--First%20Zero--Egress-0F8A61" alt="Offline-First" />
</p>

**DataPilot** is an offline-first, evidence-verified AI Business Analytics & Decision Intelligence platform. Instead of letting an LLM hallucinate unchecked SQL or process raw rows in prompt context, DataPilot compiles business questions through a **versioned semantic metric layer**, executes read-only queries inside an **isolated SQL policy engine**, verifies every figure against **cryptographic query fingerprints (`Query ID` + `SHA-256`)**, and delivers interactive BI dashboards alongside structured business strategy reports.

DataPilot is built to act as a **verifiable AI Business Analyst** rather than a raw CSV chatbot—answering three executive questions with strict separation between observed facts and causal hypotheses:
- **What happened?** — Period-over-period KPI shifts, time-series trends, and dimensional breakdowns backed by immutable snapshot IDs.
- **Why did it happen?** — Result-driven drill-downs, contribution decomposition, and correlation-bounded driver localization.
- **What should we do next?** — Prioritized investigation actions with owners, cadence, registered monitoring metrics, and explicit missing-data disclaimers.

> **Architectural Lineage & Clean-Room Implementation**
> DataPilot draws architectural inspiration from **[JetBrains Databao Agent](https://github.com/JetBrains/databao-agent)** (agent session lifecycle, structured tool execution, and query artifact ID binding) and **[Canner WrenAI](https://github.com/Canner/WrenAI)** (semantic metric/relationship modeling, schema linking, and governed SQL execution). **DataPilot is a 100% independent clean-room implementation**—it is neither a fork nor a code merge of either project. See [Open-Source References & License Audit](references/research.md).

---

## Product Walkthrough & Real UI Screenshots

![DataPilot End-to-End Walkthrough](docs/assets/datapilot-demo.gif)

| Hub · SaaS Workspace Overview | Quick Start · Zero-SQL Onboarding |
| :---: | :---: |
| ![Hub Overview](docs/assets/screenshots/01-hub.png) | ![Quick Start](docs/assets/screenshots/03-quick-start.png) |

| Model Settings · Local `0600` Credential Vault | AI Analyst · Multi-Metric NL Workbench |
| :---: | :---: |
| ![Model Settings](docs/assets/screenshots/02-model-settings.png) | ![AI Analyst](docs/assets/screenshots/04-ai-analyst.png) |

| Dashboard Studio · Linked Filter Recomputation | Strategy Advisor · Evidence-Bound Diagnosis |
| :---: | :---: |
| ![Dashboard Studio](docs/assets/screenshots/05-dashboard-studio.png) | ![Strategy Advisor](docs/assets/screenshots/06-strategy-advisor.png) |

---

## Core Capabilities

- **Zero-SQL Onboarding (`Quick Start`)**: Upload `CSV`, `XLSX`, or `Parquet` files, automatically detect column types, isolate suspected PII columns by default, audit full-table missing values and date coverage, and publish immutable DuckDB snapshots.
- **Semantic Metric Layer & Fan-Out Protection**: Recommend and version business metrics (`COUNT`, `COUNT DISTINCT`, `SUM`, `AVG`, ratios, filtered aggregates) with explicit grain and join-cardinality validation—preventing 1-to-N join inflation before any SQL runs.
- **Deterministic Multi-Metric Plan Completion**: Preserve all user-requested metrics deterministically when planning multi-step analyses, eliminating partial-plan omissions without brittle prompt-retry loops, while requesting clarification for undefined concepts (e.g., profit or ROI when cost columns do not exist).
- **Governed Read-Only SQL Engine**: Single-statement `SELECT` enforcement, SQLGlot AST allowlisting, table/column projection authorization, IPC query-fingerprint verification, read-only DuckDB subprocesses (`external_access=false`, `256 MiB` memory cap, `0 B` spill, hard wall-clock timeout & process reclamation), plus optional loopback ClickHouse support.
- **Interactive BI Dashboards (`Dashboard Studio`)**: Auto-generate or compose multi-chart Plotly dashboards with date-window and `table.column=value` dimension filters that trigger live governed SQL recomputation, versioned persistence, and cross-restart recovery.
- **Evidence-Verified Strategy Reports (`Strategy Advisor`)**: Autonomous multi-turn LangGraph workflow with `Fact Registry` and `Evidence Validation` gates—blocking fabricated numbers or causal overclaims and exporting traceable `.md` / `.json` audit bundles.
- **Four Delivery Surfaces**: Modern SaaS Streamlit Workbench, CLI (`datapilot analyze`), FastAPI (`http://127.0.0.1:8765/docs`), and idempotent Scheduled Report Jobs (`python -m datapilot.jobs`).

---

## Tech Stack & System Architecture

- **Core & Agent**: Python `3.12.14`, LangGraph, Pydantic v2, OpenAI-Compatible Function Calling (verified with DeepSeek API), SQLite FTS5 Conditional RAG
- **Semantic & Storage Engine**: SQLGlot AST Compiler & Policy Gate, DuckDB `1.5.6` (Parquet / Arrow `24.0.0`), ClickHouse (optional loopback adapter), SQLite metadata & audit ledgers
- **Frontend & Interfaces**: Streamlit `1.68.0`, Plotly `6.9.0`, FastAPI `0.166.0`, Uvicorn, OpenPyXL + DefusedXML
- **Tooling**: `uv` (reproducible lockfile `uv.lock`), `pytest`, `ruff`

```mermaid
flowchart LR
    U["User (Web UI / CLI / FastAPI / Jobs)"] --> OB["Quick Start & Studio Store (Immutable Snapshots)"]
    U --> AG["LangGraph Single-Agent Orchestrator"]
    AG --> SL["Versioned Semantic Layer & Metric Compiler"]
    AG --> RAG["Conditional FTS5 Knowledge Retrieval"]
    SL --> PG["SQLGlot AST Policy Gate & Column Auth"]
    PG --> ENG["Isolated Read-Only Worker (DuckDB / ClickHouse)"]
    ENG --> EV["Fact Registry & Numeric Evidence Verifier"]
    EV --> OUT["Interactive BI Dashboard & Grounded Strategy Report"]
```

---

## Quick Installation & Startup

DataPilot separates **one-time environment initialization** (`./setup.sh`) from **daily startup** (`./start.sh`), creating a dedicated `.venv` inside the repository without modifying system Python or Anaconda.

### 1. Prerequisites
- Git
- [`uv`](https://docs.astral.sh/uv/) package & Python manager:
  ```bash
  curl -LsSf https://astral.sh/uv/install.sh | sh
  ```

### 2. Clone & First-Time Setup (macOS / Linux)

```bash
git clone https://github.com/ASTROZ-ZZ/DataPilot.git
cd DataPilot

# Initialize isolated Python 3.12.14 .venv with all locked product dependencies (ui + api + xlsx)
./setup.sh
```

> **Air-gapped / Local Cache Mode**: If you already have a populated uv cache, run `UV_CACHE_DIR=/path/to/uv-cache ./setup.sh --offline`. Add `--dev` to also install `pytest` and `ruff`.

### 3. Daily Startup

```bash
./start.sh
```

Open **`http://127.0.0.1:8501`** in your browser. Press `Ctrl+C` in the terminal to stop.

### Windows Commands (Unverified Reference)
DataPilot V1.0 is physically verified on **macOS Apple Silicon (ARM64)**. Standard POSIX shell scripts (`setup.sh` / `start.sh`) also target Linux (**not physically verified in this release**). On **Windows PowerShell** (**unverified**), initialize and launch via `uv` directly:
```powershell
uv python install 3.12.14
uv sync --locked --no-dev --extra ui --extra api --extra xlsx
.\.venv\Scripts\python.exe -I -m streamlit run app\streamlit_app.py --server.address 127.0.0.1 --server.port 8501 --server.headless true --browser.gatherUsageStats false
```

### Other Interfaces (CLI / FastAPI / Scheduled Reports)

| Surface | Command |
| --- | --- |
| **CLI** | `.venv/bin/python -m datapilot.cli analyze --source retail_gold "最近三个完整月净营收如何变化，按渠道"` |
| **FastAPI** | `.venv/bin/python -m datapilot.api` (Interactive OpenAPI docs at `http://127.0.0.1:8765/docs`) |
| **Scheduled Jobs** | `.venv/bin/python -m datapilot.jobs run --job configs/retail_report_job.json --as-of 2025-04-15` |

---

## API Configuration & Zero-Egress Privacy Model

DataPilot **does not require an API key** to get started. Configuration resolves in three explicit priority tiers:

1. **Web UI Workspace Configuration (`Model Settings` — Recommended)**:
   - Open `⚙️ Model Settings · API 设置` in the left sidebar.
   - Select **DeepSeek Official API** (fully verified for multi-turn tool calling and semantic planning) or **OpenAI-Compatible Endpoint** (compatibility mode).
   - Enter your API Key in the password input and click **Save**. The key is stored locally in `<workspace>/model_config.json` with strict **`0600` file permissions** (gitignored), displayed only as a mask (`sk-••••••••••••••••`), and never echoed to logs or reports.
   - Click **Test Connection** explicitly whenever you want to verify connectivity (displays token usage and latency).
2. **Environment Variables / `.env`**:
   - Copy `.env.example` to `.env` and fill in `DEEPSEEK_API_KEY` (never commit `.env`).
3. **Local Deterministic Analytics Mode (Default Fallback)**:
   - When no API key is configured, DataPilot automatically runs deterministic semantic intent parsing, governed SQL execution, BI dashboard generation, and `local_deterministic` diagnosis reports completely offline.

> **Privacy Guarantee**: Saving an API key or uploading a CSV **never** authorizes outbound business data transfer. Custom uploaded datasets remain local in DuckDB by default; external model execution on custom data requires an explicit host-signed egress policy (`DATAPILOT_ENABLE_DEEPSEEK=1` + `0600` `DATAPILOT_STUDIO_POLICY`).

---

## End-to-End Walkthrough with Bundled Sample CSV

A clean 180-row synthetic e-commerce dataset is bundled at [`examples/ecommerce_orders_sample.csv`](examples/ecommerce_orders_sample.csv) (see [`examples/README.md`](examples/README.md)) so you can test the entire workflow in 2 minutes:

1. **Upload CSV**: Open `🚀 Quick Start`, upload `examples/ecommerce_orders_sample.csv`, and name the dataset `ecommerce_sample`.
2. **Inspect Schema & Quality**: Review detected types (`order_date` as `date`, `paid_amount_cents` / `refund_amount_cents` as `integer`, `channel` / `region` / `status` as `string`), confirm `180` rows and `0` missing cells (`2025-01-03 ~ 2025-04-29`), and publish the snapshot.
3. **Recommend & Publish Metrics**: Review the 7 auto-recommended metrics (order count, distinct orders/customers, total & average paid/refund amounts), optionally edit labels, and batch-publish `v1`.
4. **Ask Multi-Metric Business Questions (`AI Analyst`)**:
   ```text
   请同时分析ecommerce_sample记录数、paid_amount_cents合计和refund_amount_cents合计的趋势变化与channel构成，并给出经营策略建议
   ```
5. **Filter & Save BI Dashboard (`Dashboard Studio`)**: Generate the interactive dashboard, apply dimension filter `ecommerce_sample.status=paid`, click **Recompute**, and save as `ecommerce_exec_board`.
6. **Generate & Export Strategy Report (`Strategy Advisor`)**: Run multi-metric diagnosis to review grounded *What happened / Why / Next* findings with Query IDs, then export `.md` / `.json`.

---

## Measured Evaluation & Engineering Results

All figures below come from reproducible evaluation harnesses and persisted artifacts in `benchmarks/` and `docs/` (never extrapolated):

| Evaluation Dimension | Measured Outcome | Detailed Evidence |
| --- | --- | --- |
| **Independent NL Analytics Benchmark (V2)** | Answerable strict accuracy improved from **66.67% (32/48)** to **93.75% (45/48)** (`+27.08 pp`); full 60-case set **95.00% (57/60)**; end-to-end P95 `3.12 s` | [`docs/P5_EVALUATION_V2.md`](docs/P5_EVALUATION_V2.md) |
| **Numeric & Scope Evidence Gate** | **221 / 221** valid analytical claims accepted (**0 false rejections**); **172 / 172** injected numeric/window/source anomalies blocked (**0 missed leaks**) | [`docs/P5_EVALUATION_V2.md`](docs/P5_EVALUATION_V2.md) |
| **Dual-Engine Gold Parity (DuckDB & ClickHouse)** | **36 / 36** independent retail & mobility semantic gold cases matched identically on both DuckDB and ClickHouse | [`docs/P3_MULTI_ENGINE.md`](docs/P3_MULTI_ENGINE.md) |
| **Real Public Data (NYC Yellow Taxi)** | **100,000-row** qualified sample (screened from ~3.475M raw TLC records), **8 / 8** parity on both engines + custom Studio upload reconciled 100% against independent SQLite | [`docs/NYC_TAXI.md`](docs/NYC_TAXI.md) · [`docs/V1_ACCEPTANCE.md`](docs/V1_ACCEPTANCE.md) |
| **Scale & Latency Benchmark** | **430 / 430** formal benchmark runs up to **1,000,000** synthetic orders across native, governed-worker, and agent layers | [`docs/P3_MULTI_ENGINE.md`](docs/P3_MULTI_ENGINE.md) |
| **Live DeepSeek Multi-Metric Strategy** | Completed previously blocked multi-metric e-commerce diagnosis (`payers` `3 → 1`, `purchase_rate` `75% → 25%`, autonomous channel drill-down `web` `2 → 0`) in **3 API calls** & **12 governed SQL queries**, 100% reconciled | [`benchmarks/v1/live-final-run3.md`](benchmarks/v1/live-final-run3.md) · [`docs/V1_ACCEPTANCE.md`](docs/V1_ACCEPTANCE.md) |
| **Automated Regression Suite** | **383** automated tests (`380 passed, 11 skipped` when optional local ClickHouse server is stopped; `383/383` with ClickHouse active) | [`docs/TECHNICAL_REPORT.md`](docs/TECHNICAL_REPORT.md) |

---

## Repository Structure

```text
DataPilot/
├── app/
│   └── streamlit_app.py          # SaaS Streamlit entry (Hub, Quick Start, AI Analyst, Studios)
├── configs/
│   └── retail_report_job.json    # Sample idempotent scheduled report configuration
├── docs/                         # Architecture, PRD, security specs, evaluations & screenshots
│   ├── assets/                   # Walkthrough GIF, sanitized UI screenshots & benchmark SVGs
│   ├── ARCHITECTURE.md           # Layered engine, semantic, agent & UI design
│   ├── PROJECT_GUIDE.md          # Complete setup, CLI/API/UI & reproduction guide
│   ├── QUERY_ENGINE.md           # AST allowlist, subprocess isolation & fingerprint spec
│   ├── TECHNICAL_REPORT.md       # Comprehensive V1.0 engineering & benchmark report
│   └── V1_ACCEPTANCE.md          # Final V1.0 acceptance record & known limitations
├── examples/
│   ├── ecommerce_orders_sample.csv # Public 180-row synthetic CSV for instant onboarding
│   └── README.md                 # Sample schema walkthrough & business questions
├── benchmarks/                   # Reproducible benchmark definitions & non-secret summaries
├── references/
│   └── research.md               # Pinned-commit architectural & license review (Databao, WrenAI)
├── scripts/                      # Evaluation, ClickHouse loopback & live verification scripts
├── src/datapilot/
│   ├── agent/                    # LangGraph state machine & tool orchestration
│   ├── data/                     # Synthetic generators, exporters & NYC Taxi sample verifier
│   ├── engine/                   # DuckDB / ClickHouse adapters, AST SQL policy & isolated worker
│   ├── knowledge/                # SQLite FTS5 conditional RAG & prompt-injection sanitization
│   ├── llm/                      # DeepSeek / OpenAI-compatible adapter & durable budget ledgers
│   ├── semantic/                 # Versioned TOML metric registry, SQL compiler & evidence verifier
│   ├── studio/                   # Self-service onboarding, metric recommender, dashboards & UI theme
│   ├── api.py                    # FastAPI service
│   ├── cli.py                    # Command-line interface
│   ├── jobs.py                   # Scheduled report runner
│   └── service.py                # Unified ApplicationService facade
├── tests/                        # 383 unit, security, AppTest UI & integration tests
├── .env.example                  # Safe environment variable template (no real keys)
├── LICENSE                       # Apache License 2.0
├── NOTICE                        # Third-party & architectural reference attributions
├── pyproject.toml                # Package metadata & dependencies
├── uv.lock                       # Exact reproducible dependency lockfile
├── setup.sh                      # First-time isolated .venv installer
└── start.sh                      # Daily loopback Streamlit launcher (127.0.0.1:8501)
```

---

## FAQ & Troubleshooting

- **`./start.sh` says `.venv/bin/python` is missing or dependencies are incomplete**
  Run `./setup.sh` once from the repository root. `./start.sh` intentionally never downloads packages or mutates `.venv` during daily startup.
- **Can I use DataPilot completely offline without paying for an LLM API?**
  Yes. Leave `Model Settings` and `.env` unconfigured—DataPilot defaults to Local Deterministic Analytics mode with full CSV upload, metric publishing, BI dashboards, and deterministic diagnosis export.
- **Natural-language query asks for clarification**
  To prevent fabricated metrics, natural-language queries on custom datasets should reference published metric names (shown as purple pills above the input box) or ask for an overall summary. Asking for unmodeled concepts (e.g., `"net profit"` when no cost column exists) intentionally triggers a clarification prompt with `0 SQL` executed.
- **OpenAI-Compatible third-party provider fails on complex multi-turn strategy**
  Only DeepSeek's official API has been benchmark-verified against DataPilot's strict multi-tool JSON schema contracts. Third-party OpenAI-compatible providers can be tested via `Model Settings -> Test Connection`, and local deterministic mode remains available at all times.
- **Port `8501` is already in use**
  Stop the existing Streamlit instance (`Ctrl+C`) or run `.venv/bin/python -I -m streamlit run app/streamlit_app.py --server.address 127.0.0.1 --server.port 8502`.

---

## Known Limitations (V1.0)

1. **Local Single-User Scope**: V1.0 is designed for single-user local execution (`127.0.0.1` loopback binding, same-UID read-only query worker subprocesses without OS container/cgroup isolation; `Dockerfile` / `docker-compose.yml` are provided as configuration templates while live container runtime verification remains `deferred`).
2. **External Model Nondeterminism**: Live LLMs may occasionally emit malformed multi-tool JSON or hit output token caps; DataPilot fail-closes these runs to `partial` status rather than publishing unverified strategy prose.
3. **Quick Start Single-Table Focus**: `Quick Start` streamlines single-file (`CSV`/`XLSX`/`Parquet`) onboarding; multi-table star/snowflake join relationships should be configured in `Data Studio` and `Metric Studio`.
4. **Platform Verification**: Physically verified on **macOS ARM64 (Apple Silicon)** with Python `3.12.14`. Linux and Windows commands are provided for convenience and marked **unverified** in V1.0.

---

## Open-Source References & License

- **License**: DataPilot is licensed under the **[Apache License 2.0](LICENSE)** (see [`NOTICE`](NOTICE) for third-party and architectural attribution notices). All third-party Python dependencies in `uv.lock` use compatible permissive or file-level weak-copyleft licenses (`MIT`, `Apache-2.0`, `BSD`, `PSF-2.0`, `MPL-2.0`).
- **Architectural References** (independent implementation, zero upstream code copied):
  - [JetBrains/databao-agent](https://github.com/JetBrains/databao-agent) (reviewed at commit `6a5c676a4e93e52b814459dcb8e48911105cbe33`, `Apache-2.0 AND LicenseRef-Additional-Terms`)
  - [Canner/WrenAI](https://github.com/Canner/WrenAI) (reviewed at commit `f889292184dcff4f5d106e7d0fad0f5dcc449e0d`, `Apache-2.0` for code / `CC BY 4.0` for docs)
  - Full pinned-commit audit: [`references/research.md`](references/research.md) · [`docs/REFERENCES.md`](docs/REFERENCES.md)
