# Data Studio 和 Metric Studio

启动工作台，将侧栏切换至 Data Studio。每次选择一份 CSV、Parquet 或 XLSX。多工作表 XLSX 需要选定工作表，公式单元格与外链不接收。检查最多 20 行预览，再在数据源配置中确认字段类型、`allowed`、事实粒度及主键。多表关系用 `{"child":"orders","field":"channel_id","parent":"channels","key":"id"}` 表示多对一。字典目标需要单列主键，未匹配的非空外键拒绝发布。日期精确到日，时间戳要求显式偏移；以 UTC 时间戳直接分桶，其他业务时区使用已确认的业务日期列分桶。指标支持精确六位小数。每次发布生成独立快照及来源版本，原版本可在权限仍有效时恢复。

在 Metric Studio 输入指标名称、含义、事实表、时间和维度。通过 `value.op` 指定 `sum`、`count_rows`、`count`、`count_distinct` 或 `avg`；`combine` 可声明 `ratio`、同单位求和、求差，复合指标填写第二个运算项 `other`。用类型化过滤条件，不接收 SQL 表达式。不同口径发布为不同版本，查询引用注册定义和快照。字段撤权后，恢复旧快照不能重新启用撤销字段。

```bash
uv sync --locked --extra ui --extra api --extra xlsx
uv run datapilot studio stage csv < orders.csv
uv run datapilot studio inspect YOUR_FILE_ID
uv run datapilot studio publish < source-definition.json
uv run datapilot studio metric custom_business < metric-definition.json
uv run datapilot studio metrics custom_business
```

`studio stage` 从标准输入读字节，服务不会按客户端文件路径打开文件。浏览器同一次只移交一份文件。CSV／Parquet 单文件 32 MiB，XLSX 16 MiB／展开 128 MiB，合并输入 64 MiB；每表 250,000 行、每源 500,000 行和 64 列／表。导入单并发、120 秒、worker RSS 软门限 512 MiB。来源存于 Git 忽略的 `data/studio`。通过单向析出受控文件路径、原子发布及 SQLite 版本记录，服务端避免把未校验 staging 当作已注册来源。业务数据默认仅本地。
