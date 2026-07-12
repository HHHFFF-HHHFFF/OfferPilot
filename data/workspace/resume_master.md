# 个人主简历模板（OfferPilot 示例，可替换为你的真实简历）

## 基本信息
- 求职意向：AI 应用开发工程师 / AI Agent 工程师（秋招 / 春招）
- 核心技术栈：Python、FastAPI、LangGraph、LangChain、MCP、ChromaDB、SQLite FTS5、React、TypeScript、pytest

## 核心项目经历

### OfferPilot：个人 AI 求职多智能体协作与上下文编排平台
- **项目定位**：面向求职备考场景的全栈多智能体工作台，覆盖 JD 深度解码、代码级简历改写与面试复盘记忆沉淀。
- **底层编排**：使用 LangGraph `StateGraph` 原语重构多智能体编排（替代高层黑盒封装），实现 Fast-Path 路由、`Send` API 并行工具扇出、Critic-Refiner 子图上下文隔离，以及基于 `SqliteSaver` Checkpointer 与 `interrupt()` 的高危写操作人工审批断点续跑。
- **协议与技能**：设计双向 MCP 架构（`MCPClientManager` 统一管理外部 `stdio/HTTP` Server，并将混合 RAG 与记忆系统封装为标准 `career-context-mcp` Server 支持跨 IDE 复用）；构建 L1→L2→L3 渐进式 Skills 引擎与动态 `bind_tools` 权限裁剪。
- **混合检索与记忆**：搭建 Chroma 向量 + SQLite FTS5 BM25 + RRF + `qwen3-rerank` 混合检索链路及 Chunk 级 SHA-256 幂等入库；构建带遗忘曲线的薄弱点事件记忆与间接提示注入安全网关。

## 技能清单
- 大模型应用：LangGraph StateGraph、Function Calling 并发与容错、MCP 协议、Progressive Skills、Hybrid RAG、Agent Trajectory 评测
- 后端工程：Python 3.10+、FastAPI、SSE 流式协议、JWT/RBAC、SQLite/FTS5、asyncio、pytest
- 前端工程：React 19、TypeScript、Vite
