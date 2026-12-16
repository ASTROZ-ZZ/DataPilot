# DataPilot — 可复核的 AI 商业分析与经营决策 Agent

<p align="left">
  <a href="README.md">English</a> | <strong>简体中文</strong> ·
  <a href="docs/PROJECT_GUIDE.md">完整使用与复现指南</a> ·
  <a href="docs/TECHNICAL_REPORT.md">最终技术报告</a> ·
  <a href="docs/V1_ACCEPTANCE.md">V1.0 最终验收记录</a>
</p>

<p align="left">
  <img src="https://img.shields.io/badge/版本-V1.0-37C99A" alt="V1.0" />
  <img src="https://img.shields.io/badge/Python-3.12.14-4DA3FF" alt="Python 3.12.14" />
  <img src="https://img.shields.io/badge/双引擎-DuckDB%20%7C%20ClickHouse-8B7CFF" alt="DuckDB and ClickHouse" />
  <img src="https://img.shields.io/badge/编排-LangGraph-FFB84D" alt="LangGraph" />
  <img src="https://img.shields.io/badge/自动化测试-383%20项-37C99A" alt="383 Tests" />
  <img src="https://img.shields.io/badge/许可证-Apache--2.0-4DA3FF" alt="Apache-2.0 License" />
  <img src="https://img.shields.io/badge/数据隐私-离线优先·零未授权外发-0F8A61" alt="Offline-First" />
</p>

**DataPilot** 是一个**离线优先、证据可复核**的智能商业分析与经营决策平台。它不是让大模型直接拼接不可控 SQL 或读取全量明细表的简单 CSV 聊天工具，而是通过**版本化业务语义层**编译指标口径、在**隔离只读引擎**中下推聚合计算、使用**查询指纹（`Query ID` + `SHA-256`）与事实注册表**逐项复核数字证据，最终输出可联动重算的动态 BI 看板与有数据依据的经营策略报告。

DataPilot 致力于成为真正的 **AI 商业分析师**，围绕以下三层经营问题严格区分已验证事实与待验证假设：
- **What happened（业务发生了什么）** — 基于不可变数据快照的 KPI 汇总、时间趋势、同环比对比与多维拆解。
- **Why did it happen（哪些因素可能解释变化）** — 依据中间查询结果自主追加下钻拆解与贡献度分解，明确相关性与因果边界。
- **What should we do next（应该采取什么行动）** — 输出带优先级、责任角色、执行频率、注册监控指标及待补数据清单的可审核行动建议。

> **架构思想来源与自主实现声明**
> 本项目参考了 **[JetBrains Databao Agent](https://github.com/JetBrains/databao-agent)**（会话生命周期、结构化工具注册与查询产物 ID 绑定）与 **[Canner WrenAI](https://github.com/Canner/WrenAI)**（商业语义层、指标与关系定义及受控 SQL 门禁）的设计思想，**全部核心代码均为 100% 独立自主实现**，并非直接合并、分支派生或复制上述两个开源项目。固定版本调研与许可证核查详见 [`references/research.md`](references/research.md)。

---

## 产品实际演示与界面截图

![DataPilot 产品端到端操作演示](docs/assets/datapilot-demo.gif)

| Hub · 现代 SaaS 首页总览 | Quick Start · 零 SQL 快速接入向导 |
| :---: | :---: |
| ![Hub 首页总览](docs/assets/screenshots/01-hub.png) | ![Quick Start 快速接入](docs/assets/screenshots/03-quick-start.png) |

| Model Settings · 本地 `0600` 凭据配置 | AI Analyst · 自然语言多指标分析工作台 |
| :---: | :---: |
| ![Model Settings](docs/assets/screenshots/02-model-settings.png) | ![AI Analyst](docs/assets/screenshots/04-ai-analyst.png) |

| Dashboard Studio · 维度筛选实时重算看板 | Strategy Advisor · 证据绑定经营策略顾问 |
| :---: | :---: |
| ![Dashboard Studio](docs/assets/screenshots/05-dashboard-studio.png) | ![Strategy Advisor](docs/assets/screenshots/06-strategy-advisor.png) |

---

## 核心功能特性

- **零门槛新用户引导（`Quick Start`）**：自助上传 `CSV`、`XLSX` 或 `Parquet`，自动识别字段类型、默认隔离疑似隐私列、核验全表缺失值与真实时间覆盖，一键发布不可变只读 DuckDB 快照。
- **版本化语义层与 JOIN 扇出保护**：基于已授权表结构智能推荐业务指标（记录数、去重数、求和、均值、比率、带条件聚合），支持批量编辑与语义校验发布，从编译层阻断一对多 JOIN 重复计数与未定义概念（如无成本字段时的“净利润”）伪造。
- **确定性多指标需求保留与计划补全**：用户明确要求同时分析多项业务指标时，确定性保留必需指标总体基线并允许模型围绕真实中间结果自主追加下钻任务，避免多指标遗漏与无效重试循环。
- **多重防护只读 SQL 引擎**：单条 `SELECT` 限制、SQLGlot AST 语法白名单、表/列投影授权、父子进程 IPC 执行指纹复算、DuckDB 只读受限子进程（禁外部访问与扩展加载、`256 MiB` 内存上限、`0 B` 落盘溢写、硬超时强杀与进程回收），并支持绑定本地回环 ClickHouse。
- **可交互动态 BI 看板（`Dashboard Studio`）**：一键生成或自由编排多图表 Plotly 看板，支持全局日期窗口与 `表名.字段名=值` 维度过滤触发真实 SQL 重算、版本化命名保存与重启后自动恢复。
- **有查询证据的经营策略报告（`Strategy Advisor`）**：内置 `Fact Registry` 与 `Evidence Validation` 数字门禁，拦截手写伪造数字与因果越界断言，支持一键导出 `.md` 策略报告与 `.json` 审计证据包。
- **四种产品交付形态**：现代 SaaS Streamlit 网页工作台、命令行 CLI（`datapilot analyze`）、FastAPI 服务（`http://127.0.0.1:8765/docs`）及幂等定时报告任务（`python -m datapilot.jobs`）。

---

## 技术栈与系统架构

- **Agent 与编排层**：Python `3.12.14`、LangGraph、Pydantic v2、Function Calling（已通过 DeepSeek 官方 API 实测）、SQLite FTS5 条件式业务知识检索（Conditional RAG）
- **语义与计算引擎层**：SQLGlot AST 编译器与权限门禁、DuckDB `1.5.6`（Parquet / PyArrow `24.0.0`）、ClickHouse（可选回环适配）、SQLite 元数据与预算审计台账
- **前端与接口层**：Streamlit `1.68.0`、Plotly `6.9.0`、FastAPI `0.166.0`、Uvicorn、OpenPyXL + DefusedXML
- **工程与质量保障**：`uv`（精确锁文件 `uv.lock`）、`pytest`、`ruff`

```mermaid
flowchart LR
    U["用户入口 (Web 工作台 / CLI / FastAPI / 定时任务)"] --> OB["Quick Start & Studio 存储 (不可变数据快照)"]
    U --> AG["LangGraph 单 Agent 状态编排"]
    AG --> SL["版本化业务语义层 & 指标编译器"]
    AG --> RAG["SQLite FTS5 条件式知识检索"]
    SL --> PG["SQLGlot AST 白名单 & 表列授权门禁"]
    PG --> ENG["隔离只读查询子进程 (DuckDB / ClickHouse)"]
    ENG --> EV["Fact Registry 事实注册 & 数字证据校验"]
    EV --> OUT["交互式 BI 看板 & 证据绑定经营策略报告"]
```

---

## 快速安装与日常启动

DataPilot 将**首次环境初始化**（`./setup.sh`）与**日常启动**（`./start.sh`）严格分离，自动在项目根目录创建独立 `.venv`，绝不污染系统 Python 或 Anaconda 环境。

### 1. 前置依赖
- Git
- [`uv`](https://docs.astral.sh/uv/) 包与 Python 版本管理器：
  ```bash
  curl -LsSf https://astral.sh/uv/install.sh | sh
  ```

### 2. 克隆仓库与首次安装（macOS / Linux）

```bash
git clone https://github.com/ASTROZ-ZZ/DataPilot.git
cd DataPilot

# 根据 uv.lock 初始化独立的 Python 3.12.14 .venv（含 ui + api + xlsx 全部产品依赖）
./setup.sh
```

> **离线缓存辅助安装**：若已有本地 uv 缓存目录，可执行 `UV_CACHE_DIR=/path/to/uv-cache ./setup.sh --offline`。如需同时安装 `pytest` 与 `ruff` 开发工具，可加 `--dev`。

### 3. 日常启动

```bash
./start.sh
```

在浏览器访问 **`http://127.0.0.1:8501`** 即可开始使用；终端按 `Ctrl+C` 停止服务。

### 跨平台说明与 Windows 参考命令
DataPilot V1.0 已在 **macOS Apple Silicon (ARM64)** 上完成全流程实机验证；`setup.sh` / `start.sh` 采用标准 POSIX Shell 编写，适用于 Linux（**本版本未在 Linux 实体机验证**）。**Windows PowerShell**（**未实机验证**）可直接使用 `uv` 初始化并启动：
```powershell
uv python install 3.12.14
uv sync --locked --no-dev --extra ui --extra api --extra xlsx
.\.venv\Scripts\python.exe -I -m streamlit run app\streamlit_app.py --server.address 127.0.0.1 --server.port 8501 --server.headless true --browser.gatherUsageStats false
```

### 其他运行入口（CLI / FastAPI / 定时报告）

| 入口 | 启动命令 |
| --- | --- |
| **CLI 命令行** | `.venv/bin/python -m datapilot.cli analyze --source retail_gold "最近三个完整月净营收如何变化，按渠道"` |
| **FastAPI 接口** | `.venv/bin/python -m datapilot.api`（浏览器访问 `http://127.0.0.1:8765/docs` 查看交互文档） |
| **定时自动报告** | `.venv/bin/python -m datapilot.jobs run --job configs/retail_report_job.json --as-of 2025-04-15` |

---

## 网页端 API 配置与数据隐私保护

无需配置任何 API Key 即可完整体验 DataPilot。系统按以下三级优先级解析模型配置：

1. **网页端工作区配置（`Model Settings` — 推荐）**：
   - 在左侧导航进入 `⚙️ Model Settings · API 设置`。
   - 选择 **DeepSeek 官方 API**（已通过本项目多轮工具调用与语义规划验证）或 **OpenAI-Compatible 接口**（兼容模式）。
   - 在密码框填入 API Key 并保存，密钥仅以 **`0600` 权限**保存在本地 `<工作区>/model_config.json`（已被 Git 忽略），界面仅显示掩码（`sk-••••••••••••••••`），绝不写入日志或报告。
   - 可显式点击「🔌 测试连接」检验连通性与 Token 耗时。
2. **宿主环境变量 / `.env`**：
   - 复制 `.env.example` 为 `.env` 并填写 `DEEPSEEK_API_KEY`（严禁提交 `.env`）。
3. **本地确定性分析模式（默认免密钥回退）**：
   - 未配置外部模型时自动启用，在本地零网络外发条件下完成语义解析、受控 SQL 聚合、动态看板与 `local_deterministic` 诊断报告生成。

> **隐私零外发默认边界**：配置 API Key 或上传数据文件**不代表授权向外部模型发送业务数据**。用户上传的自有数据默认仅在本地 DuckDB 内完成聚合；外部模型接入自有数据需显式开启 `DATAPILOT_ENABLE_DEEPSEEK=1` 并提供宿主签名的 `0600` 出站许可策略。

---

## 使用内置公开示例 CSV 快速体验完整流程

仓库随附一份 180 行小型合成电商订单数据集 [`examples/ecommerce_orders_sample.csv`](examples/ecommerce_orders_sample.csv)（字段说明见 [`examples/README.md`](examples/README.md)），无需下载外部大型文件即可两分钟跑通全链路：

1. **上传数据**：进入 `🚀 Quick Start · 快速接入`，上传 `examples/ecommerce_orders_sample.csv`，数据集标识设为 `ecommerce_sample`。
2. **字段与质量核验**：确认自动识别出的 `order_date`（日期）、`paid_amount_cents` / `refund_amount_cents`（整型分）、`channel` / `region` / `status`（维度）及 `180` 行 `0` 缺失摘要，点击发布只读快照。
3. **智能指标推荐与批量发布**：检查系统自动推荐的 7 项业务指标（记录数、订单/客户去重数、实付/退款总额与均值），一键校验并批量发布 `v1`。
4. **自然语言多指标商业分析（`AI Analyst`）**：点击进入分析工作台，直接提问：
   ```text
   请同时分析ecommerce_sample记录数、paid_amount_cents合计和refund_amount_cents合计的趋势变化与channel构成，并给出经营策略建议
   ```
5. **动态 BI 看板联动重算与保存（`Dashboard Studio`）**：一键生成看板，输入全局维度过滤 `ecommerce_sample.status=paid` 点击「重新计算看板」观察受控 SQL 实时重算，并命名保存为 `ecommerce_exec_board`。
6. **经营问题诊断与导出（`Strategy Advisor`）**：选择多项核心指标运行诊断，查看带 Query ID 证据链的 *What happened / Why / Next* 报告并下载 `.md` / `.json`。

---

## 真实评估与工程实测结果

以下指标均来自仓库 `benchmarks/` 与 `docs/` 中可复现的真实评测记录，无任何外推或虚报：

| 评测维度 | 实际测量结果 | 详细报告链接 |
| --- | --- | --- |
| **独立自然语言评测集（V2 同题配对）** | 可回答题严格准确率从原版 **66.67% (32/48)** 提升至 **93.75% (45/48)**（`+27.08` 个百分点）；全集 60 题达 **95.00% (57/60)**；端到端 P95 `3.12 s` | [`docs/P5_EVALUATION_V2.md`](docs/P5_EVALUATION_V2.md) |
| **证据与数字复核门禁** | **221 / 221** 条有效业务声明零误拒；**172 / 172** 条注入异常（错数、越权来源、错时间窗）零漏拦 | [`docs/P5_EVALUATION_V2.md`](docs/P5_EVALUATION_V2.md) |
| **DuckDB / ClickHouse 双引擎金标** | 零售与出行两套独立业务金标在双引擎上各 **36 / 36** 严格一致通过 | [`docs/P3_MULTI_ENGINE.md`](docs/P3_MULTI_ENGINE.md) |
| **NYC Yellow Taxi 真实公开数据** | 从约 347.5 万条原始 TLC 记录筛选 **100,000 行**合格样本，双引擎各 **8 / 8** 通过，Studio 自定义导入与独立 SQLite 对账 100% 一致 | [`docs/NYC_TAXI.md`](docs/NYC_TAXI.md) · [`docs/V1_ACCEPTANCE.md`](docs/V1_ACCEPTANCE.md) |
| **百万行级性能基准** | 同一合成快照下完成 **430 / 430** 次正式测量，最高覆盖 **100 万订单**，分层对账原生、受控子进程与 Agent 耗时 | [`docs/P3_MULTI_ENGINE.md`](docs/P3_MULTI_ENGINE.md) |
| **真实 DeepSeek 多指标自主策略复验** | 曾因指标遗漏被拦截的合成电商多指标题，经确定性计划补全后仅用 **3 次 API 调用**、**12 条受控 SQL** 完整覆盖 `payers`（`3 → 1`）与 `purchase_rate`（`75% → 25%`）及 `web` 渠道归零诊断，独立核算 100% 一致 | [`benchmarks/v1/live-final-run3.md`](benchmarks/v1/live-final-run3.md) · [`docs/V1_ACCEPTANCE.md`](docs/V1_ACCEPTANCE.md) |
| **全量自动化测试回归** | 共 **383 项**自动化测试（未启动本机 ClickHouse 服务时为 `380 passed, 11 skipped`；启动 ClickHouse 集成实测为 `383/383`） | [`docs/TECHNICAL_REPORT.md`](docs/TECHNICAL_REPORT.md) |

---

## 项目目录结构

```text
DataPilot/
├── app/
│   └── streamlit_app.py          # SaaS 风格 Streamlit 主入口（Hub、Quick Start、AI Analyst、各 Studio）
├── configs/
│   └── retail_report_job.json    # 幂等定时自动报告任务示例配置
├── docs/                         # 架构规范、安全设计、评测报告、验收记录与界面截图资源
│   ├── assets/                   # 产品操作演示 GIF、脱敏高清截图与评测图表 SVG
│   ├── ARCHITECTURE.md           # 引擎、语义层、Agent 与 UI 分层架构文档
│   ├── PROJECT_GUIDE.md          # 完整安装、四入口操作与实验复现指南
│   ├── QUERY_ENGINE.md           # AST 白名单、只读子进程隔离与执行指纹规范
│   ├── TECHNICAL_REPORT.md       # V1.0 完整工程技术与评测总结报告
│   └── V1_ACCEPTANCE.md          # V1.0 最终产品验收批准记录与已知限制
├── examples/
│   ├── ecommerce_orders_sample.csv # 180 行公开合成电商示例 CSV（开箱即用）
│   └── README.md                 # 示例数据字段说明与推荐分析问题
├── benchmarks/                   # 可复现基准测试定义与脱敏结果摘要
├── references/
│   └── research.md               # Databao Agent 与 WrenAI 固定 commit 架构及许可证核查报告
├── scripts/                      # 金标评估、ClickHouse 受控实例与真实验收脚本
├── src/datapilot/
│   ├── agent/                    # LangGraph 单 Agent 状态图与工具调用编排
│   ├── data/                     # 合成数据生成器、导出器与 NYC Taxi 样本校验
│   ├── engine/                   # DuckDB / ClickHouse 适配器、AST SQL 策略与隔离 worker
│   ├── knowledge/                # SQLite FTS5 条件式 RAG 与提示词注入清洗
│   ├── llm/                      # DeepSeek / OpenAI 兼容模型适配与持久化预算台账
│   ├── semantic/                 # TOML 版本化语义注册表、SQL 编译器与数字证据复核
│   ├── studio/                   # 新用户引导、智能指标推荐、动态看板、策略工作流与 SaaS 主题
│   ├── api.py                    # FastAPI 接口服务
│   ├── cli.py                    # CLI 命令行入口
│   ├── jobs.py                   # 定时自动报告调度器
│   └── service.py                # 统一 ApplicationService 应用门面
├── tests/                        # 383 项单元、安全策略、AppTest 界面与双引擎集成测试
├── .env.example                  # 安全的环境变量占位模板（不含真实密钥）
├── LICENSE                       # Apache License 2.0 开源许可证
├── NOTICE                        # 第三方依赖与架构参考项目归属声明
├── pyproject.toml                # Python 项目与可选依赖声明
├── uv.lock                       # 精确锁定的可复现依赖清单
├── setup.sh                      # 首次克隆独立 .venv 初始化脚本
└── start.sh                      # 日常本地回环启动脚本（127.0.0.1:8501）
```

---

## 常见问题与故障排查（FAQ）

- **执行 `./start.sh` 提示缺少 `.venv/bin/python` 或依赖异常？**
  请先在项目根目录运行一次 `./setup.sh`。为保证日常启动稳定且不篡改运行环境，`./start.sh` 在日常启动时不会联网下载或同步依赖。
- **不配置任何大模型 API Key 可以使用吗？**
  完全可以。未配置外部 API 时，DataPilot 默认运行在本地确定性分析模式，支持完整的 CSV/XLSX/Parquet 上传、指标推荐与发布、自然语言聚合图表、动态 BI 看板及确定性诊断报告导出。
- **为什么自然语言提问时系统提示“需要澄清”？**
  为防止编造虚假业务口径，对自有数据集提问时请包含已发布指标名称（输入框上方紫色胶囊标签所示）或询问“整体经营概况”；若询问表中根本不存在的业务概念（如无成本列时询问“净利润”或“ROI”），系统会在执行 SQL 前主动请求澄清（`0 SQL`）。
- **配置第三方 OpenAI-Compatible 服务商后多步策略生成失败？**
  目前仅 DeepSeek 官方 API 经过本项目严格多工具 JSON Schema 契约与业务金标验证；第三方兼容接口建议先在 `Model Settings` 点击「🔌 测试连接」核验基础连通性，日常亦可使用本地确定性诊断模式。
- **`8501` 端口已被占用怎么办？**
  先关闭已有终端中的 Streamlit 进程（`Ctrl+C`），或指定其他本地回环端口运行：`.venv/bin/python -I -m streamlit run app/streamlit_app.py --server.address 127.0.0.1 --server.port 8502`。

---

## 当前版本限制（V1.0）与开源参考

- **当前版本已知限制**：
  1. **本地单用户定位**：V1.0 面向本地单用户桌面环境交付（默认仅监听 `127.0.0.1`，查询子进程采用同 UID 只读隔离，未启用 OS 级容器/cgroup 沙箱；仓库内 `Dockerfile` / `docker-compose.yml` 为部署配置模板，实际容器运行保持 `deferred`）。
  2. **外部大模型非确定性波动**：真实外部模型偶发多工具 JSON 格式或长度截断异常时，受控契约与证据门禁会安全失败关闭并降级为 `partial`，绝不输出未经核验的伪完整报告。
  3. **Quick Start 单表快速导入**：`Quick Start` 聚焦单文件快速接入；多表主外键关联建模请通过高级 `Data Studio` 与 `Metric Studio` 配置。
  4. **跨平台实测范围**：已在 **macOS ARM64 (Apple Silicon, Python 3.12.14)** 完成完整实机验证；Linux 与 Windows 启动指令仅作参考，在 V1.0 中标记为**未实机验证**。
- **开源许可证与参考项目**：
  - **项目许可证**：DataPilot 采用 **[Apache License 2.0](LICENSE)** 开源发布（第三方依赖与架构参考项目版权及归属声明详见 [`NOTICE`](NOTICE)）。`uv.lock` 中全部第三方依赖均为兼容的宽松或文件级弱传染开源许可（`MIT`、`Apache-2.0`、`BSD`、`PSF-2.0`、`MPL-2.0`）。
  - **架构设计参考**：[JetBrains/databao-agent](https://github.com/JetBrains/databao-agent)（固定调研 commit `6a5c676a4e93e52b814459dcb8e48911105cbe33`，`Apache-2.0 AND LicenseRef-Additional-Terms`）与 [Canner/WrenAI](https://github.com/Canner/WrenAI)（固定调研 commit `f889292184dcff4f5d106e7d0fad0f5dcc449e0d`，代码 `Apache-2.0` / 文档 `CC BY 4.0`），零上游代码复制。详见 [`references/research.md`](references/research.md)。
