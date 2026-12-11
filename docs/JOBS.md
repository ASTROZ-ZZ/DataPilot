# 本地商业分析任务

任务定义为类型化 JSON。含来源、指标、引擎、离线模型、时区、触发频率、完整月窗口、维度、对比方式、异常阈值、超时、最多执行次数及输出格式。[零售示例](../configs/retail_report_job.json)

```bash
uv run python -m datapilot.jobs tick --job configs/retail_report_job.json \
  --now 2025-05-15T09:00:00+08:00 --store data/reports/demo
uv run python -m datapilot.jobs run --job configs/retail_report_job.json \
  --as-of 2025-04-15 --store data/reports/demo
uv run python -m datapilot.jobs status --store data/reports/demo
```

`tick` 单次检查时钟。每日报告从当地触发时点起可运行，周报只在周一触发，月报只在每月一日触发。频率与分析窗口分开配置，每次报告使用已结束的公历月。历史运行需要显式参考日。两个命令走同一应用服务，使用获授权的 DuckDB 或由宿主注册的 ClickHouse。当前无常驻调度进程，浏览器和容器也不会自动启动任务。

一个输出库同一时间只允许一个任务由进程锁执行。SQLite 保存任务与周期键、配置摘要、运行 ID、尝试及事件。重复周期复用已发布结果，配置或参考日冲突返回显式状态。报告由临时目录原子发布，包含 JSON 与 Markdown，命中规则时额外生成 `alerts.json`。中断留下的运行会被标记后按剩余尝试处理。只有超时、部分执行错误及宿主 I/O 错误按固定预算重试。停止信号通过共享 RunControl 请求引擎取消，报告仅在验证通过后发布。

固定阈值比较已验证的变化率绝对值。同比基期未覆盖或分母为零时输出 `insufficient_data`。结论表示变化观测与触发规则，保留对应 Query ID，供本地分析复核。

实际使用受控时钟获得 4 月 140.00 CNY，环比在阈值内，同比证据不足。同一参考日的手动重复取得相同 Run ID。历史运行得到 3 月 140.00 CNY，环比 +40.00% 并生成证据关联告警。真实业务数值通过 P2 分析与证据层，异常规则、失败重试、停止和幂等另有独立测试。

P5-02 新增 NYC 本地样本报告路径。配置 `source_id=nyc_taxi_yellow_sample`、`metrics=["count","recorded_charge"]` 和本地 DuckDB，并由宿主设置 `DATAPILOT_NYC_SAMPLE`。数据窗口固定在 2025 年 1 月。每个指标保留快照、查询 ID 和执行指纹，样本不支持可比基期时标记 `insufficient_data`。终态失败不覆盖原结果，源恢复后可在下一周期或以新 Job ID 执行。[实际验收](P5_DELIVERY.md)
