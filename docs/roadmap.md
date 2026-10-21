# OfferPilot 演进路线图

## V1（已完成）
- **LangGraph 原语编排内核**：彻底替代高层黑盒 `create_agent`，基于显式 `StateGraph`、Reducer、Fast-Path 路由、`Send` API 并行扇出、独立 `critic_refiner` Subgraph、Verifier 防穿帮核验及 `SqliteSaver` Checkpointer + `interrupt()` HITL 人工审批。
- **Tool Calling 治理层**：统一 `ToolRegistry`、RBAC ∩ Skill 白名单动态 `bind_tools` 裁剪、可信 `user_id` 强绑定、Schema 预校验、超时降级、Tool Output Compaction、外部抓取间接提示注入扫描与 PII 脱敏。
- **双向 MCP 架构**：支持 `stdio` 与 `Streamable HTTP` 的 `MCPClientManager`；内置 `filesystem`、`fetch`（带 SSRF 防护）与自研 `career-context-mcp` Server（支持跨 Cursor / Claude Desktop 复用）。
- **渐进式 Skills 引擎**：YAML Frontmatter 自动发现 + L1 轻量目录 / L2 按需 SOP / L3 参考量表三层渐进加载，内置 `jd_gap_analysis`、`code_grounded_resume`、`interview_postmortem` 三套技能。
- **混合 RAG 与遗忘曲线记忆**：Chroma + SQLite FTS5 + RRF + `qwen3-rerank` + Chunk 级幂等入库；求职画像与带 `mastery_level` / `next_review_at` 的薄弱点复训记忆。
- **全栈工作台与双轨评测**：FastAPI + JWT/RBAC + SSE（含 `plan_update`、`tool_event`、`approval_required` 与 `/approve` 恢复接口）+ React 19 工作台 + 离线 pytest + Agent Trajectory 消融评测。

## V2（后续规划）
- 接入 `github` MCP Server 深度读取远程仓库 Commit、PR 与 Issue 证据。
- 新增 `adversarial_mock_interview`（3 轮递进压力模拟面试）与 `pre_interview_briefing`（考前 10 分钟速览卡）两个 Skill。
- 扩展投递看板为多阶段拖拽看板，并增加 OpenTelemetry 分布式链路导出。
