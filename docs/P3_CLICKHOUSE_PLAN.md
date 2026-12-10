# P3-02 本机 ClickHouse 部署与复现

使用 ClickHouse 26.11.14.9 官方 macOS AArch64 单文件制品，下载文件为 195,235,345 B，官方 SHA-256 为 `97b57dce7c07f8ca8735bfb4ac953317cb9a938e2938ab6154ff45dee6243556`。首次运行官方包会自解压并替换执行副本。本机派生 Mach-O 为 945,470,919 B，本机 SHA-256 为 `dc4c82006078b69ad25570bcf4c565a85a3725fa4e4e8de85c8bb0b7a7ca1e3c`，通过 `codesign --verify --strict`。启动脚本验证固定制品，将仍为发布包的原文件拷贝到独立运行目录再执行。macOS 版本支持有限。[官方发布资产](https://github.com/ClickHouse/ClickHouse/releases/expanded_assets/v26.11.14.9-stable) · [官方平台说明](https://clickhouse.com/support/platforms)

## 在当前用户权限下启动

将核验后的发布文件保存在忽略目录。选取每次新建的实例目录，服务与数据目录都保存在本机。

```bash
mkdir -p data/p3-clickhouse/bin
binary=data/p3-clickhouse/bin/clickhouse-26.11.14.9
curl --fail --location --proto '=https' --proto-redir '=https' \
  --max-filesize 225000000 \
  https://github.com/ClickHouse/ClickHouse/releases/download/v26.11.14.9-stable/clickhouse-macos-aarch64 \
  --output "$binary"
LC_ALL=C shasum -a 256 "$binary"
chmod 700 "$binary"
uv run python scripts/p3_clickhouse_server.py "$binary" data/p3-clickhouse/local-demo
```

待就绪后另开终端。使用已有 10 万订单 Parquet 目录运行真实集成测试。若需在另一台机器重建同样数据，运行 P3-01 生成命令。

```bash
uv sync --locked --extra ui
export DATAPILOT_CLICKHOUSE_TEST_INSTANCE=data/p3-clickhouse/local-demo
export DATAPILOT_CLICKHOUSE_TEST_DATA=data/p3-scale.kBjxDs/100k/parquet

uv run pytest tests/test_clickhouse_engine.py -q
uv run python -m datapilot.evaluation \
  --clickhouse-instance "$DATAPILOT_CLICKHOUSE_TEST_INSTANCE"
uv run python -m datapilot.engine --dataset tests/fixtures/retail_gold \
  --database data/p3-clickhouse/demo-query.duckdb \
  --clickhouse-instance "$DATAPILOT_CLICKHOUSE_TEST_INSTANCE"
```

在服务终端按 Ctrl+C，等待显示已回收，再检查 `lsof -nP -iTCP:18123 -iTCP:19000 -sTCP:LISTEN`。重跑 CLI 用新的 DuckDB 路径。自动化测试未设置实例环境变量时有 10 个集成用例跳过。

已退出的实例可在相同主机和路径用原命令加 `--resume` 启动。启动器检查旧配置的目录与端口绑定，保留原账号、数据库和运行日志。已有监听时先核对归属，避免并行启动第二个实例。

## 数据与控制边界

宿主先验证现有合成数据与 manifest 并物化成 DuckDB。ClickHouse loader 按授权列用 ArrowStream 分批写入独立 MergeTree 快照，核对计数后设置表列 SELECT 权限并返回注册对象。订单与行程按业务月份分区，主事实按日期和键排序。MergeTree 排序键本身不保证 PK 唯一，来源的完整性校验仍由可信导入负责。只读用户凭据、临时库、进程采样和错误日志均位于忽略目录。

Agent 查询复用 SQLGlot 解析、作用域授权与投影。适配器仅在可信宿主中生成物理库名，从逻辑 DuckDB 方言编译到 ClickHouse 方言，确认同一快照与业务语义。ClickHouse 的精确去重、空分组聚合、JOIN、日期和金额处理接受独立金标复核。QueryEvidence 记录后端及扫描统计，指纹对应最终 UTF-8 SQL 载荷。宿主取消使用可信控制连接和 Query ID。模型只接触已有的受控工具。

实例绑定 `127.0.0.1`，服务跟踪预算 1 GiB，单查询 256 MiB、2 线程、30 秒、最多读 1200 万行和 256 MiB。保留启用的 AST 和响应行数、字节预算。外部表访问由 AST、库表 SELECT 权限与主机白名单限制。本机账户持有相同 OS 用户权限。回环 HTTP 不使用 TLS，部署不构成生产级 OS 沙箱。宿主额外监控 RSS、系统内存余量和磁盘，采样会遗漏亚秒峰值。
