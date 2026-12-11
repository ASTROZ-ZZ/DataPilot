# Dashboard Studio

在工作台选择 Dashboard Studio，从同一数据源及快照添加指标、算子、维度、时间粒度与图表，调整组件顺序和基础宽度。结构化配置可以在本页查看及编辑。需要事件算子时，使用已确认的事件映射。查询组件持有来源、快照、指标版本与有效窗口；保存生成新的看板版本。旧版本在其固定快照仍为活动快照时可以复算，历史来源需要恢复时先在 Data Studio 执行恢复。

- 将联动规则保存为 `{"origin":"channel_view","targets":["customer_kpi"]}`，在控件选择来源组件 ID 和 `field=value`。值来自已授权的维度，过滤传给受控查询。同一看板中无效组件显示局部错误，避免混入过期结果。
- 使用日期及维度控件重新计算，然后在组件展开证据。比率和去重数在新窗口从数据库重新聚合。保存后的看板可用 CLI 或 API 同样执行。
- 导出为保留有效窗口及证据的 JSON 分析报告。生成的图表和局部限制在当前运行内可复核。
- AI 只能提出类型化看板草稿，后端复核数据源、指标、版本、维度及图表兼容性。自动化测试使用确定性模型，真实供应商链路按 R4 专项验收。

```bash
uv run datapilot studio save-board < dashboard.json
uv run datapilot studio run-board board_id
```

REST 支持 `POST /v1/studio/dashboards` 保存、`GET /v1/studio/dashboards/{id}` 恢复及 `POST /v1/studio/dashboards/render` 重新执行。
