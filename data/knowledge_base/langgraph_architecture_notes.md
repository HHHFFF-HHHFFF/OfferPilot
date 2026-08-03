# LangGraph 生产级编排架构与高频面试笔记

## 1. LangGraph 与 LangChain 的本质区别
- LangChain 提供原子组件（Model、Prompt、Retriever、Tool）；LangGraph 是基于显式状态机的有向图（`StateGraph`）执行引擎。
- 高层黑盒封装（如 `create_agent`）把循环控制、工具调度与状态合并隐藏在内部，难以精细控制复杂分支、并行扇出与人工审批。
- 生产级编排应直接使用 `StateGraph`、显式 `TypedDict` 状态与 Reducer（如 `add_messages`、`operator.add`）、条件边（Conditional Edges）以及子图（Subgraph）上下文隔离。

## 2. Checkpointer 与 Human-in-the-Loop（HITL）
- LangGraph 通过 Checkpointer（如 `SqliteSaver` / `AsyncSqliteSaver` / `PostgresSaver`）按 `thread_id` 在每个 Superstep 落盘状态快照，支持断点续跑、失败重试与时间旅行（Time Travel）。
- 高危写操作（如修改本地简历、更新生产数据库）应在审批节点调用原生 `interrupt(payload)` 主动挂起图执行，待用户审核后通过 `Command(resume=decision)` 恢复执行，确保不可绕过。

## 3. Send API 动态并行与防死循环治理
- 面对多源 I/O 拉取（抓取 JD + 读本地源码 + 查 RAG + 查记忆），可在条件边返回多个 `Send("worker_node", payload)` 实现动态并行 Fan-out，再由 `Annotated[list, operator.add]` Reducer 自动汇聚结果。
- 防死循环必须组合使用：显式 `retry_count < max_retries` 条件边限制 + 图级 `recursion_limit` 硬熔断 + 单工具超时与降级策略。
