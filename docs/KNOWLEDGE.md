# 本地业务知识检索

语料按业务域和段落维护在 [corpus.toml](../src/datapilot/knowledge/corpus.toml)。每个段落记录文档 ID、源文件、业务域、段落 ID、版本和内容指纹。新增或修订段落后重新构建 SQLite FTS5 索引。应用按来源白名单选择零售或出行域。检索在预处理后的中文双字词组和英文词项上用 BM25 排序，默认返回最多三条。

Agent 调用 `retrieve_business_knowledge`，每次分析最多一次。问题及域由宿主绑定，工具不接受路径或外部地址。知识文本保留在本地引用中，模型只收到命中或未命中状态。知识内容不参与 SQL 编译、指标版本选择、授权和结果验证。包含冲突口径及命令文字的测试语料仍可检索，真实净营收结果继续与独立金标一致。

```bash
uv run python -m datapilot.knowledge --output logs/p4-knowledge.json
uv run pytest tests/test_knowledge.py -q
```

24 个独立预期覆盖两域、指标口径、同义词、歧义、越域及无关问题。20 个可回答场景的 Recall@3、Hit Rate@3 和 MRR 均为 1.0，4/4 无答案场景正确空返回。检索中位时间约 0.065 ms，单台机器单次评测。额外真实引擎测试验证口径冲突与恶意文本隔离。本阶段使用关键词检索。向量、混合检索和真实模型任务准确率未验证。[逐题测量](../benchmarks/p4_knowledge_results.json)
