# 开源项目参考

## Databao Agent
https://github.com/JetBrains/databao-agent
学习 Agent 入口、状态/工具注册、模型供应商、数据连接、测试。此前讨论认为适合 Python Agent 架构；具体当前依赖、许可证及 API 以 P0-01 固定 commit 核验为准。

## WrenAI
https://github.com/Canner/WrenAI
https://docs.getwren.ai/
学习商业语义模型、指标/关系定义、schema linking、SQL 生成及执行、验证和数据连接。避免完整复制复杂前后端。优先学习设计并独立实现最小语义注册表。

## 调研记录要求
为两仓库分别记录：URL、commit hash、日期、LICENSE/NOTICE 和依赖许可、启动方式、实际入口文件、3–5 个关键实现文件及作用、调用链、测试、可复用/不可复用边界、风险、是否实际运行。未检验内容标未知。默认只作为架构参考；若拟复制或引入代码须先审查许可并经用户批准，保留归属。不要直接执行未经检查的安装脚本。

## Coding Agent 官方资料
- Codex AGENTS.md: https://learn.chatgpt.com/docs/agent-configuration/agents-md
- Antigravity Rules: https://antigravity.google/docs/rules/
- Antigravity Workflows: https://antigravity.google/docs/ide-workflows/
两者支持根目录 AGENTS.md；具体版本的加载状态以工具实际检查为准。
