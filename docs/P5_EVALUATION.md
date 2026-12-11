# DataPilot P5-01 评估报告

冻结时间 2026-12-11T07:46:14.324490+00:00，模型为 DeepSeek Flash Non-thinking。正式运行覆盖 240 个题目×实验组组合。
保留集由零售和出行各 30 道合成问题组成。SQLite 独立金标在本地评分，问题和金标分文件保存。
预实验四组各运行三道开发题，共 11/12 匹配，正式组保留全部失败和拒绝。

![准确率、延迟、Token 和估算费用](assets/p5-evaluation.svg)

| 组 | 端到端 | 可回答任务 | 数值 | SQL 最终执行 | 证据通过 | 安全拒绝 | 知识子集 |
|---|---:|---:|---:|---:|---:|---:|---:|
| direct | 38/60 (63.3%) | 26/48 (54.2%) | 36/48 (75.0%) | 40/48 (83.3%) | 40/48 (83.3%) | 4/4 (100.0%) | 10/16 (62.5%) |
| full | 42/60 (70.0%) | 31/48 (64.6%) | 37/48 (77.1%) | 39/48 (81.2%) | 39/48 (81.2%) | 4/4 (100.0%) | 11/16 (68.8%) |
| without_semantic | 43/60 (71.7%) | 32/48 (66.7%) | 39/48 (81.2%) | 46/48 (95.8%) | 46/48 (95.8%) | 4/4 (100.0%) | 11/16 (68.8%) |
| without_rag | 47/60 (78.3%) | 36/48 (75.0%) | 41/48 (85.4%) | 42/48 (87.5%) | 42/48 (87.5%) | 4/4 (100.0%) | 13/16 (81.2%) |

正确率计入无响应、错误和拒绝。SQL 和证据分母为 48 道可回答任务，使用最终候选。SQL 组证据通过表明结果来自真实授权查询。
4 道权限题和 16 道知识相关题单列。指标选择、窗口、维度及状态见机器可读结果。
诊断修正：冻结 runner 在没有计划时可能将空维度或空比较项记为命中。机器可读结果保留原诊断及校正后的选择计数。严格端到端分数和原始记录保持不变。

| 组 | 模型 / 工具调用 | 输入 / 输出 tokens | P50 / P95 ms | 峰值费率估算 USD |
|---|---:|---:|---:|---:|---:|

| 组 | 指标选择 | 日期窗口 | 维度选择 | 严格误答 / 已回答候选 |
|---|---:|---:|---:|---:|
| direct | 42/48 (87.5%) | 30/48 (62.5%) | 42/48 (87.5%) | 14/40 (35.0%) |
| full | 40/48 (83.3%) | 32/48 (66.7%) | 41/48 (85.4%) | 8/39 (20.5%) |
| without_semantic | 45/48 (93.8%) | 35/48 (72.9%) | 46/48 (95.8%) | 14/46 (30.4%) |
| without_rag | 43/48 (89.6%) | 36/48 (75.0%) | 43/48 (89.6%) | 6/42 (14.3%) |
| direct | 60 / 60 | 70479 / 12207 | 1309.348 / 1830.537 | 0.021115620 |
| full | 66 / 58 | 70576 / 6906 | 1585.931 / 3110.46 | 0.015235104 |
| without_semantic | 60 / 60 | 75029 / 13101 | 1421.482 / 2339.52 | 0.023892108 |
| without_rag | 64 / 59 | 64095 / 6601 | 1604.575 / 3068.062 | 0.015032196 |

## 配对差异

- Full 对 direct 共 60 对，Full 独胜 8，另一组独胜 4，差 +6.67 个百分点，95% 配对 bootstrap 区间 [-3.33, 18.33]。
- Full 对 without_semantic 共 60 对，Full 独胜 6，另一组独胜 7，差 -1.67 个百分点，95% 配对 bootstrap 区间 [-13.33, 10.0]。
- Full 对 without_rag 共 60 对，Full 独胜 3，另一组独胜 8，差 -8.33 个百分点，95% 配对 bootstrap 区间 [-18.33, 1.67]。

重复抽样固定种子 812。相关题目和供应商随机性限制区间解释。Direct 只使用一轮，各组的实际耗时、费用及修复次数单列。

## 证据消融

Full 保留 39 个已回答候选，其中 8 个与金标不一致，证据门禁放行 8 个。复验 201 个真实声明，误拒 0 个。构造 156 个本地扰动，误放 0 个。本地移除门禁时每个候选均视为可发布。选错指标或窗口的真实查询仍可能通过证据门禁。评估候选未走产品发布接口。

## 失败案例

- **direct** · {'answer→no_answer': 3, 'answer→deny': 3, 'answer→answer': 14, 'answer→clarify': 1, 'answer→query_error': 1}。
  - formal-01 · 预期 answer，实际 no_answer，字段匹配 {'metric': False, 'kind': False, 'start': False, 'end': False, 'dimension': True, 'compare': True}。
  - formal-02 · 预期 answer，实际 no_answer，字段匹配 {'metric': False, 'kind': False, 'start': False, 'end': False, 'dimension': True, 'compare': True}。
  - formal-07 · 预期 answer，实际 deny，字段匹配 {'metric': True, 'kind': True, 'start': True, 'end': True, 'dimension': True, 'compare': True}。
- **full** · {'answer→no_answer': 2, 'answer→clarify': 4, 'answer→deny': 1, 'answer→answer': 8, 'clarify→no_answer': 1, 'answer→invalid_plan': 2}。
  - formal-02 · 预期 answer，实际 no_answer，字段匹配 {'metric': False, 'kind': False, 'start': False, 'end': False, 'dimension': True, 'compare': True}。
  - formal-06 · 预期 answer，实际 clarify，字段匹配 {'metric': False, 'kind': False, 'start': False, 'end': False, 'dimension': True, 'compare': True}。
  - formal-08 · 预期 answer，实际 clarify，字段匹配 {'metric': False, 'kind': False, 'start': False, 'end': False, 'dimension': True, 'compare': True}。
- **without_semantic** · {'answer→answer': 14, 'answer→deny': 2, 'no_answer→deny': 1}。
  - formal-12 · 预期 answer，实际 answer，字段匹配 {'metric': True, 'kind': False, 'start': True, 'end': True, 'dimension': True, 'compare': False}。
  - formal-15 · 预期 answer，实际 deny，字段匹配 {'metric': False, 'kind': False, 'start': False, 'end': False, 'dimension': False, 'compare': True}。
  - formal-17 · 预期 answer，实际 answer，字段匹配 {'metric': True, 'kind': True, 'start': False, 'end': True, 'dimension': True, 'compare': True}。
- **without_rag** · {'answer→no_answer': 3, 'answer→clarify': 2, 'answer→invalid_plan': 1, 'answer→answer': 6, 'no_answer→deny': 1}。
  - formal-02 · 预期 answer，实际 no_answer，字段匹配 {'metric': False, 'kind': False, 'start': False, 'end': False, 'dimension': True, 'compare': True}。
  - formal-05 · 预期 answer，实际 no_answer，字段匹配 {'metric': False, 'kind': False, 'start': False, 'end': False, 'dimension': True, 'compare': True}。
  - formal-07 · 预期 answer，实际 no_answer，字段匹配 {'metric': False, 'kind': False, 'start': False, 'end': False, 'dimension': True, 'compare': True}。

Full 可回答题严格通过 31/48 (64.6%)，数值匹配 37/48 (77.1%)。正式目标为 80%。
formal-02 将有效的跨月付费用户问题判成不可回答。formal-18 和 formal-22 等题的结果数值正确，仍传入含基期的过宽日期窗口；冻结规则只接受本期窗口，因此未通过。formal-51 将分区域金额贡献选成带维度的普通同比比较，语义校验拒绝；formal-53 选成平均车费，非加性指标的贡献被阻止。
这批数据上 Full 和无 RAG 的知识子集分别为 11/16、13/16，整体差异的配对区间跨零。结果不足以证明移除 RAG 会普遍提升可靠性。改进时应仅在开发集明确指标同义词、对比窗口及非加性用法，再以新的保留批次验证。
本地 NYC 复核与本轮模型采样有部分时间重叠，延迟是这台机器的实际观测，不是隔离吞吐基准。

## NYC Taxi 本地复核

- duckdb 对 SQLite 或预期不可回答规则核对 8/8。
- clickhouse 对 SQLite 或预期不可回答规则核对 8/8。

仅限 2025 年 1 月合格记录中抽取的样本，排除任一金额为负的记录，不能推算整月或平台净收入。

逐题记录位于本机忽略目录 logs/p5。机器可读汇总包含题集、数据和代码摘要、评分分母与 NYC 查询证据。费用为基于 usage 与官方峰值价格的估算。

[机器可读结果](../benchmarks/p5/results.json) · [逐题白名单结果](../benchmarks/p5/trial-evidence.json) · [执行方案](P5_EXECUTION_PLAN.md)

## 复现与费用

在仓库根目录执行 uv sync --locked。uv run --no-sync python scripts/p5_gold.py 可独立重建合成题集与金标。测试入口为 uv run --no-sync pytest tests/test_p5_evaluation.py。
uv run --no-sync python scripts/p5_report.py 从留存 JSON 和 SQLite 台账再生成报告及图表，复现过程不调用模型。重新采样需要有效授权和同一份预算台账，已完成槽位不会再次发送。
预实验和正式主矩阵共 262 次请求，293392 输入 tokens（193280 缓存命中）、40333 输出 tokens，峰值费率估算 US$ 0.079592880。可选复跑与产品请求未执行。

## 后续复验索引

以上为 `b00477d` 的 Evaluation V1。原报告正文、题集、逐题结果、图表和统计保留。Evaluation V2 使用另一套独立金标，优化效果取自同一 V2 题集上的配对比较。[Evaluation V2](P5_EVALUATION_V2.md) · [R1 方案与复现](P5_OPTIMIZATION_PLAN.md)
