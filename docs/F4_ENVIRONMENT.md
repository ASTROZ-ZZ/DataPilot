# F4 产品运行环境与一键启动

F4 为本次唯一执行项，状态 review。基线 `791a253`，正式项目 18/19。检查日期为 2026-12-12。

## 历史与当前环境核查

所有路径相对项目根目录。

| 环境 | 当前存在 | 证据及用途 |
| --- | --- | --- |
| `.venv` | 是 | P0-02 创建，Python 3.12.14，指向 uv 管理的 ARM64 解释器；本轮修复为长期产品环境 |
| `data/p5-product-env` | 是，约 520 MiB | P5 产品和近期全量验收，`logs/p5/product/sync.log` 记录创建并安装 76 包，后续增加 XLSX |
| `data/p5-isolated-env` | 是 | P5/R1 独立验收，脚本显式配置该 UV_PROJECT_ENVIRONMENT |
| `data/p3-clickhouse/full-env` | 是 | P3/P4 全量环境，`logs/p4/check.sh` 显式使用 |
| `data/p3-clickhouse/accept-1796911778/core-env` | 是 | P3 独立核心环境，保留 Python 3.12.14 配置 |
| `data/repro-env` | 当前无该目录 | 旧使用指南示例。没有创建、删除的可靠历史证据 |

验收脚本长期设置 `UV_PROJECT_ENVIRONMENT=data/p5-product-env` 和 `UV_CACHE_DIR=.uv-cache`，上述临时环境变量只作用于对应进程及子进程。项目缓存约 930 MiB，用户缓存 `~/.cache/uv` 约 198 MiB，二者均存在。没有查到缓存清理指令的本地日志，但这不足以证明历史上任何缓存项均未被清理。

修复前根目录 Python 为 3.12.14，PyArrow 为 24.0.0，缺 NumPy、Pandas、Streamlit、Plotly、API 及 XLSX extras。共享完整依赖实际装在独立环境。历史进度记录曾执行带及不带 UI 的同步，但未找到一次明确卸载全部 UI 包的日志。当前只读 `uv sync --locked --offline --dry-run` 确认省略 extras 会移除 29 个可选包；本轮仅预演此操作，未实际执行移除。哪个历史命令直接造成缺失仍未知。

当前普通 Shell 的 `command -v streamlit` 为 `/opt/anaconda3/bin/streamlit`，该脚本首行为 `#!/opt/anaconda3/bin/python`。当项目环境缺少该可执行文件时，按名称执行 Streamlit 会继续从 PATH 找到它，这与负责人报告相符。Anaconda Python 3.11、NumPy 2.4.6 的实际 ABI 失败没有在本轮重新执行，未修改其安装。

锁文件 registry 为 `https://pypi.org/simple`。不同 registry 的缓存条目分别存储，临时改镜像会改变解析输入。离线镜像预演在重新解析时报告该源缓存没有 DuckDB，原镜像操作的 `uv.lock needs to be updated` 完整日志没有留存，不能将该具体错误声称为本轮已复现。原来源和全部 extras 的 locked 离线同步成功，证明现有 pyproject 与 uv.lock 一致，无需更新锁文件。

## 修复与启动

执行了以下一次性初始化，全部复用项目缓存，新增网络下载 **0 字节**。安装 30 包，其中 1 项为重装可编辑项目；无新增依赖定义和锁文件差异。

```bash
UV_CACHE_DIR="$PWD/.uv-cache" UV_PROJECT_ENVIRONMENT="$PWD/.venv" \
  uv sync --locked --offline --extra ui --extra api --extra xlsx
./start.sh
```

当前产品环境 `du -sh .venv` 约 **519 MiB**，该数字包含验收导入产生的字节码，文件硬链接可能使多个目录大小不可直接相加。产品版本为 Python 3.12.14、NumPy 2.5.5、Pandas 3.1.2、PyArrow 24.0.0、Streamlit 1.68.0、Plotly 6.9.0、FastAPI 0.166.0、Uvicorn 0.56.0、openpyxl 3.1.5、defusedxml 0.7.1。已逐项核对锁文件。

`start.sh` 通过自身目录定位项目，直接使用产品解释器，以隔离模式防止外部 Python 路径注入，并清除对子进程可能产生影响的 Python 路径变量。启动前检查版本和产品依赖。没有 uv 同步、下载或安装步骤，默认 127.0.0.1:8501 并禁用使用统计。缺环境或依赖时给出一次性修复命令。脚本不自动读取 .env，宿主模型配置沿用既有明确授权。

## 实际验收

- 从 `/private/tmp`、PATH 中 Anaconda 优先的 Shell 执行脚本成功。宿主进程命令为项目 `.venv/bin/python -I -m streamlit`，仅在回环监听；进程打开文件中未发现 Anaconda 路径。
- 宿主请求 `/_stcore/health` 返回 `ok`。受沙箱限制，同一回环地址在沙箱内 curl 失败，宿主健康请求和真实浏览器均成功。
- 真实浏览器依次打开 AI Analyst、Data Studio、Metric Studio、Dashboard Studio、Strategy Advisor、Automation & Reports，六页均显示，无导入错误。本轮只打开页面，没有发起模型分析。
- NumPy、Pandas、PyArrow、Plotly、Streamlit、DataPilot 服务及工作流等均从产品解释器成功导入，Arrow/Pandas 实际转换结果为 `{"n":[1,2]}`。
- `sh -n start.sh`、缺环境报错及非法参数退出验证通过，缺环境修复提示包含完整 extras。产品 UI／产品服务／smoke 专项 **10/10**，11.76 秒。
- 本地 Ruff check、格式检查、Git 差异检查通过。locked 全 extras 离线 dry-run 显示 `Would make no changes`。pyproject.toml、uv.lock、.python-version 无变化。
- 没有运行新一轮业务评估或付费 API，既有请求台账仍为 P5 530 次、扩展 43 次。验收后关闭本轮 Streamlit，产品 .venv、所有既有验收环境和缓存保留。

本地原始验收日志位于 Git 忽略的 `logs/f4/`。此次业务回归限定与启动环境有关的 10 项，335 项既有全量结果属于前一阶段记录。后续阶段按 F4 → F1 → F3 → F2 → F5 → F6 分别授权、验收及提交。
