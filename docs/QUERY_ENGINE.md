# P1-02 DuckDB 受限查询引擎

## 从终端运行

```bash
uv sync --locked
uv run python -m datapilot.engine --dataset tests/fixtures/retail_gold \
  --database data/p1-02/retail-gold.duckdb
uv run pytest tests/test_duckdb_engine.py
```

命令物化金标 CSV，输出授权 schema、聚合结果、拒绝示例和普通 EXPLAIN 的 JSON 证据。重复运行时使用新的数据库文件名。导入 P1-01 生成目录可用 `--source-id demo_retail --format parquet --dataset data/generated/p1-01-retail-128`，也可指定 `--format csv`。`data/`、`*.duckdb` 及临时文件由 Git 忽略。

```python
from pathlib import Path

from datapilot.engine import DuckDBEngine, QueryRequest, import_retail

source = import_retail(
    Path("tests/fixtures/retail_gold"),
    Path("data/p1-02/restricted-gold.duckdb"),
    source_id="retail_gold",
    kind="csv",
    grants={"orders": ("order_id", "order_date", "channel_id")},
)
with DuckDBEngine([source]) as engine:
    print(engine.inspect_schema("retail_gold"))
    request = QueryRequest("retail_gold", "SELECT COUNT(*) AS orders FROM orders")
    engine.validate(request)
    print(engine.execute_readonly(request))
    print(engine.explain(request))
```

可信调用方设置源目录、数据库目标和 `grants`。省略授权配置时，授权该零售数据源的五张表和全部字段。一个实例中的来源 ID 唯一，重新注册使用新文件并以新快照初始化引擎。

## 导入与执行链

1. `import_retail` 校对生成源的 manifest、身份、版本、固定文件名、类型、行数、字节和 SHA-256。手写金标走单独的 CSV 入口，使用 `expected.json` 确认身份，按文件内容生成快照。文件检查和读取使用同一打开句柄，拒绝符号链接与非普通文件。
2. 临时数据库按可信 Arrow schema 建立五张物化表和主外键，并分批写入。金额为 BIGINT，日期为 DATE。写连接关闭后用同文件系统硬链接原子发布，目标已存在或检查失败就无法发布新库。manifest 校验和用于检测内容变化，来源目录及文件仍需可信。
3. `execute_readonly` 和 `explain` 走同一 `prepare_sql`，在 SQLGlot 绑定授权 schema 后，为每次物理扫描投影允许字段。应用再加入结果探测上限，对计划请求加普通 EXPLAIN 前缀。执行入口仅接收来源 ID 和 SQL。
4. 应用为授权执行分配 Query ID，通过 IPC 发送最终 SQL 与授权指纹。worker 复算接收文本的指纹，再用 DuckDB 原生解析检查语句数量和类型，最后使用同一 SQL 文本调用 `execute`。宿主负责超时、取消、关闭与进程回收。

## SQL 策略与证据

允许单条 SELECT、显式列、过滤和排序、非递归 CTE、SELECT 子查询、显式 ON 和 CROSS JOIN，以及白名单标量函数与聚合。简单标识符可用双引号，支持表别名、列别名、嵌套作用域。CTE 名称不得遮蔽当前授权表名。通配符只允许 `COUNT(*)`。LIMIT/OFFSET 仅接受非负整数字面量，较小的用户 LIMIT 被保留，应用最多读取 `max_rows + 1` 行判断截断。

修改语句、多语句、外部表函数、系统目录、跨库或 schema 限定引用、扩展和配置命令均被拒绝。用户 SQL 中的 EXPLAIN、EXPLAIN ANALYZE 同样拒绝。计划入口只生成普通 EXPLAIN。无法验证的语句默认拒绝。SQLGlot 备用语法分支禁止输出原始 SQL。

### SQL 指纹绑定

```text
原始 SQL → original_sql_sha256
  → AST 解析、授权、投影改写与受信任的 EXPLAIN / LIMIT
  → 最终 SQL + authorized_sql_sha256 → IPC
  → worker 对接收的同一 SQL 文本复算，指纹不一致即拒绝
  → DuckDB 原生检查语句数和类型 → execute(同一 SQL 文本)
```

所有指纹均对严格 UTF-8 编码的字节计算 SHA-256，收录为十六进制字符串。`original_sql_sha256` 覆盖调用方的原始文本，包含原始空白和注释。无效 UTF-8 文本在授权前拒绝，原始指纹为空。`authorized_sql_sha256` 覆盖重写完毕、将交给 DuckDB 的完整语句，包含应用添加的上限与普通 EXPLAIN 前缀。worker 对 JSON 解码后的相同 SQL 文本复算，原生语句分类使用该字符串，随后不再改写。收到启动标记时才填充 `executed_sql_sha256`，表示 worker 已核对指纹并进入执行路径，查询是否成功仍由 `status` 区分。

原始 SQL 明文只在父进程处理请求时使用，最终 SQL 暂存于父进程、IPC 管道和 worker，应用不把两者写入证据或日志。调用者可对手中精确原文执行 `sha256(sql.encode("utf-8")).hexdigest()` 独立比较；核对执行指纹时须持有同一最终语句，或用原文、相同版本、授权 schema、预算和操作重新构造后核对。无法从指纹反推出 SQL。普通 SHA-256 提供内容完整性比对，无法认证同时替换 SQL 和指纹的调用方。EXPLAIN 及查询结果仍可能包含已授权查询字面值，披露由调用方控制。

### QueryEvidence 与 QueryResult

| 内容 | 字段 |
|---|---|
| 请求与数据快照 | `query_id`、`source_id`、`snapshot_id`、`operation`、`status` |
| 时间与输出 | UTC `started_at`、`elapsed_ms`、`returned_rows`、`truncated`，列名、DuckDB 类型和行在同一 `QueryResult` |
| SQL 内容 | `original_sql_sha256`、`authorized_sql_sha256`、`executed_sql_sha256` |
| 预算与进程 | `budget`、`execution_started`、`worker_pid`、`worker_exit_code`。有结果时返回同一真实连接读取的 `worker_settings`，包含最终配置与 UID/EUID |
| 错误 | `error.code`、固定说明 `error.message`、可序列化的 `error.retryable`。权限拒绝及指纹不匹配均为 false |

错误码区分 parse_error、permission_denied、source_error、execution_error、query_timeout、query_cancelled、resource_limit。权限拒绝不可重试。执行失败和超时可供后续任务在有限预算内评估重试。

## 资源与已知限制

| 项目 | 默认 |
|---|---:|
| 返回行数 | 200 |
| 序列化响应 | 1 MiB |
| 查询截止时间 | 30 秒，包含验证和进程启动 |
| DuckDB memory_limit | 256 MiB |
| DuckDB 线程数 | 2 |
| DuckDB spill 配额 | 0 字节 |
| SQL 长度与 AST 节点 | 16 KiB / 512 |
| 每引擎实例并发 | 1 |

默认值为 8 GB 本机保留空间。只读连接保护物化库的持久内容，关闭外部访问、扩展自动安装和加载、未签名扩展与持久化 secrets，并锁定配置。`disabled_filesystems` 保持空，物化数据库仍依赖本地文件系统来打开和读取快照。内置 SQL 策略、只读模式和 external access 配置共同限制访问；若 worker 或原生代码遭到控制，本地文件权限仍是剩余风险。

worker 由 `subprocess.Popen` 启动新的 Python 解释器，multiprocessing start method 不适用于此启动路径。worker 与父进程使用相同 UID/EUID 及宿主文件权限，未为 worker 分配独立用户、容器或专用 OS 沙箱。**P1-02 提供进程故障隔离、DuckDB 只读限制和 SQL 安全策略；当前不构成生产级 OS sandbox。**

总截止时间包含验证及启动。可信宿主可配置更短的 execution_timeout_s，父进程一旦收到 worker 的 STARTED 标记即收紧截止时间，总上限保持不变。证据的执行标记和固定错误说明区分执行前超时与执行中超时。截止时间到达后，父进程终止活动 worker，随后用 `communicate()` 排空并等待子进程，由 Popen 上下文关闭管道并确认退出。显式 `cancel()` 走同一终止与回收分支，`close()` 等待活动任务退出。每次查询使用新的 stdin/stdout 管道和连接。硬截止通过终止工作进程实现，实际返回可能包括进程调度和清理时间。

返回行数和字节上限不约束数据库扫描量。序列化响应上限在 worker 读取有界行数后检查。DuckDB `memory_limit` 主要是 buffer-manager 预算，Python、Arrow 和 DuckDB 的其他分配均可能使用额外内存。目前没有 cgroup、容器或进程级 OS 内存硬上限。恶意本地进程并发篡改源文件的防护及跨平台部署仍待验证，Parquet 直查留到 P3。

一对多 JOIN 能通过技术授权。金标查询净营收为 38,000 分，连接明细再累加订单金额会得到 56,000 分。业务粒度与关联基数校验归入 P2-01。

## ClickHouse 适配器

P3-02 经同一受控逻辑 SQL 入口支持 ClickHouse。快照和账号由宿主登记，语义层只使用 Engine Protocol。ClickHouse 的指纹覆盖实际发送的 UTF-8 SQL，证据标注后端、输出和可获得的原生查询扫描统计。DuckDB worker 字段在 ClickHouse 上为空，查询状态按 ClickHouse 原生 Query ID 核对。固定本机部署为试验环境。[权限、预算与复现](P3_CLICKHOUSE_PLAN.md)
