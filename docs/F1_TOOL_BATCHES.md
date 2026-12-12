# F1 工具批次与工作流可靠性 · review

2026-12-12，基线 cb57975。范围仅限协议、串行执行与回归。F4 已由负责人验收。P5-02 仍为 review，正式项目 18/19。

## 诊断与证据边界

- [R5 首轮](../benchmarks/p5_studio/acceptance-summary.json)的 cart_first 和 service_first 均记录 HTTP 200、tool_calls、2 项且未执行。692d171 的工作台使用通用 OpenAICompatibleModel，要求恰好一个调用。
- a882514 后工作台用专用适配器强制指定一个函数名。旧工作流将 analyze 和 finish 折叠成 choose_next；当前产品 analyst_service.analyze 使用 CompletionBudget 与事实引用，分别声明 plan、analyze、submit_strategy。后续分析只有 analyze 一个工具定义，未走折叠分支。两条工作台路径都经过原 SingleDecisionAdapter 的单元素解包。指定函数名约束了工具种类，无法保证同名函数仅出现一次。
- [事实引用复验](../benchmarks/p5_studio/strategy-evidence-results.json)的第 528、530 次请求分别返回 3、2 项。在解包处已经触发 model_invalid_response，后续的授权、引用检查和 SQL 都未执行。日志中的 wire_sha256 是请求摘要。未保存逐项响应原文，无法确认调用是独立、重复、冲突还是越权，亦不能断言模型为何这样生成。
- 普通问答使用 llm/adapter.py 的单步协议与 last_tool_call。工作台推荐指标、看板、初始计划和报告提交都需要单个对象。继续限制这些入口的基数，防止多份相互冲突的提交。测试中的脚本模型可省略单项 ID，真实 DeepSeek 请求必须有 ID。

## 本轮执行契约

1. llm/models.py 提供有序 calls 和严格单项访问，单项消费者收到多项会报错。studio/egress.py 校验结束原因、指定函数、非空唯一 ID、参数对象和重复 JSON 键。只有 analyze 或全为分析的 choose_next 可以成批。批次上限 4，匹配最近四项观察窗口。拒绝混合收尾，拒绝未知工具。
2. studio/workflow.py 在执行前按同一个批前事实集合解析 basis，复用授权范围、TaskProposal、OperatorRequest、任务去重和事实作用域检查。同批成员不能引用彼此。比较方向只对比较算子有意义，时间粒度仅对趋势有意义，不能靠无效参数变化重复计费。允许独立的不同指标或比较方式。未尝试推断所有自然语言冲突。
3. 每项消耗一个分析任务位置。每次运行至多 8 项、20 条 SQL、90 秒。预检以算子 SQL 上界相加，普通任务 1、总体比较 2、异常 3、分组比较与贡献各 4，执行时按实际 SQL 逐条检查和计数。模型额度 6–10 次，保留报告及修复额度。单查询预算、SQL Guard、出站许可、请求前计费及 6144 字节请求上限不变。超长消息仍可能失败关闭。
4. LangGraph 每次执行一个任务，先耗尽已审队列，再作下一次决策。每次 SQL 开始前标记在途，任务结束保存结果、事实、待办及计数。恢复时只处理尚未启动的后缀；在途结果未知则终止，不猜测成功或重发。取消在任务与 SQL 边界检查，不承诺即时中断底层查询。运行期失败保留已验证前缀，标明失败成员和未执行后缀；预检拒绝整轮，无该批 SQL，不再向供应商发送请求。
5. llm/adapter.py 构造前一轮 assistant.tool_calls 与逐个 role=tool、tool_call_id 消息。结果从 GovernedModel 已过滤的观察按 task_id 取出，缺失或重复匹配会停止。完整查询 ID、指纹与证据留在本机。策略提交仍须通过完成度、事实作用域及报告验证。工作台不会把部分报告计为完整策略。

## 离线验收

[逐任务记录和渲染文本](../benchmarks/p5_studio/f1-offline-traces.json)保留本轮实际 Query ID、SQL 指纹、事实 ID 与批内顺序。使用隔离元数据库和原合成快照进行本地读查询。R4 使用已存任务与建议，R5 复用已存首轮 requirements，按记录数量重建后续分析调用。名称、参数、调用 ID 与报告文字属于测试输入。未取得历史供应商完整响应，未验证线上策略质量。

| 离线路径 | 脚本轮次 | 实际 SQL | 观察 |
| --- | ---: | ---: | --- |
| R4 电商 | 3 | 6 | 总体、渠道及策略与历史保存结果一致 |
| 服务三项 | 3 | 8 | 完成率 50%→40%，类别比较、分组和趋势串行执行，4 项事实，完整渲染 |
| 电商两项后提前交报告 | 3 | 10 | 购买用户 3→1，渠道用户与转化率均查到。还缺判断转化率下降所需的总体比较，requirement_3 未满足，partial |
| 电商两项后另发总体比较 | 4 | 12 | 总体购买转化率 75%→25%，完成度通过，完整渲染 |

服务的 member_0 对应 task_2 和 fact_c4828084c81349d5_2，类别比较的基期分组 Query ID 为 f153e81b74414822bcf6d05e53c8f9e2。电商补查使用独立的 extra 调用和 task_4。此补查由脚本选择，不能推断真实模型必然作出同样选择。历史真实结果仍为完整策略 0/2。

可在现有隔离环境执行以下命令。协议测试使用临时账本与内存 HTTP 传输，合成测试夹具执行真实查询，按历史结束标签与数量验证多项回传。原始合成工作区和现场回放日志均不入库。

```sh
data/p5-product-env/bin/python -I -m pytest -q tests/test_studio_batches.py tests/test_expansion_protocol.py tests/test_deepseek.py tests/test_studio_workflow.py tests/test_studio_completion.py tests/test_studio_fact_strategy.py
```

## 执行结果

全量收集 359 项，包含新增 24 项及上述 86 项协议相关用例。隔离解释器运行全套 pytest，348 通过、11 跳过（225.65 秒）。复用本地 ClickHouse 及已有数据库绑定补跑 11 个依赖实例的用例，11 通过（4.45 秒）。两次去重覆盖 359 项，失败 0。Ruff check 和格式检查通过。产品启动脚本健康检查返回 ok。临时 Streamlit、ClickHouse 均已停止。日志在本机 logs/f1/。未安装依赖，未调用外部模型。产品扩展台账维持 43/76，剩余 33。
