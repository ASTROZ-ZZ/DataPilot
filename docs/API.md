# 本地分析 API

```bash
uv sync --locked --extra api
uv run --extra api python -m datapilot.api
curl -fsS http://127.0.0.1:8765/openapi.json
curl -fsS http://127.0.0.1:8765/analyze \
  -H 'Content-Type: application/json' \
  -d '{"source":"retail_gold","question":"最近三个完整月净营收"}'
```

端点包括 `/health`、`/ready`、`/sources`、`/metrics?source=retail_gold`、`/capabilities`、`/knowledge/search` 和 `/analyze`。客户端可传注册来源、问题、参考日、引擎名、模型模式及是否检索知识。默认离线，宿主可开启经批准的合成模型试用。CLI、Streamlit 和 API 共用 ApplicationService、指标编译和证据验证。NYC 仅可本地聚合，响应的 Agent Run ID 为 null。[产品配置和样本](PROJECT_GUIDE.md)

宿主可以设置 `DATAPILOT_CLICKHOUSE_INSTANCE`、`DATAPILOT_CLICKHOUSE_RETAIL_GOLD_DB`、`DATAPILOT_CLICKHOUSE_RIDES_GOLD_DB`。先用 P3 可信导入将合成源注册到回环实例，再将对应物理库名填给宿主。请求体不能传入连接地址、路径或凭据。实际 HTTP 验收覆盖 DuckDB 零售 380 CNY 和 ClickHouse 出行 150 USD。

开发服务只监听且接收回环客户端。请求体 8 KiB，最多两个分析并发，默认分析等待上限 45 秒。超时请求触发同一个 RunControl 的撤销，执行中的分析继续占用并发配额直到 worker 退出。请求可用含 32 个小写十六进制字符的 `X-Request-ID` 关联，使用 `POST /analyses/{request_id}/cancel` 发出取消。API 测试验证取消信号、限流和超时返回。真实两引擎的取消由各自的集成测试验证。该服务供本机开发，当前没有生产级身份认证或多租户隔离。

结构化事件按 Request ID、Analysis Run ID 关联 Agent Run ID、Query ID、SQL 校验、查询状态、延迟、模型和工具计数与证据结果。模型未报告 Token 时字段为空。事件只包含预定义字段，不记录请求内容、认证头、密钥、原始数据或 SQL 文本。验证失败返回固定错误码。

## 容器配置

Dockerfile 使用固定版本的 Python 和 uv，按锁文件安装 API extra，使用普通用户。Compose 默认禁用容器网络，根文件系统只读，临时库写入受限的 tmpfs。镜像上下文仅包含程序、锁文件和合成夹具。

```bash
docker compose up --build -d
docker compose exec datapilot python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8765/ready').read().decode())"
docker compose down
```

本机未检测到 Docker 或 Podman。配置已编写，镜像构建、容器启动及健康检查尚未实测。
