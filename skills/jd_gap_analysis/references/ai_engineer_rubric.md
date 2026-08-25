# 2026 AI 应用 / Agent 工程师岗位能力评估量表（L3 Reference）

| 评估维度 | 核心考察点 | 加分证据示例 |
| --- | --- | --- |
| **Agent 编排层** | LangGraph `StateGraph` 显式状态机、条件边、`Send` 并行、Subgraph 隔离、Checkpointer 持久化与 HITL `interrupt()` | 能讲清去黑盒理由、防死循环熔断机制与断点恢复流程 |
| **Tool Calling & MCP** | 并发工具调度、Schema 校验与容错、Tool Output Compaction、双向 MCP（Host + 自研 Server） | 能演示跨 IDE 复用自研 MCP Server 及安全权限裁剪 |
| **Skills & 上下文工程** | Progressive Disclosure（L1→L2→L3）、动态 `bind_tools` 裁剪、防 Context Rot | 有全量 Prompt vs 渐进式加载的 Token 节省消融数据 |
| **RAG 与记忆系统** | 混合检索（向量+BM25+RRF+Rerank）、Chunk 级幂等入库、分层语义记忆与遗忘策略 | 有固定测试集的 Recall@K / MRR / nDCG 消融数据 |
| **工程安全与可观测性** | FastAPI SSE、JWT/RBAC、间接提示注入防护、PII 脱敏、Trace 落库、Agent 离线评测 | 有离线 pytest 覆盖率与 Trajectory 评测报告 |
