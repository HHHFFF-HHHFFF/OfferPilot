# OfferPilot PRD：面向 AI 工程师求职的多智能体协作与上下文编排平台

> **文档版本**：v1.0  
> **目标定位**：面向 AI 应用 / AI Agent 工程师求职者的**个人求职多智能体编排与上下文工作台（OfferPilot）**，覆盖 JD 深度解码、代码级防穿帮改简历与面试复盘记忆沉淀。

---

## 1. 项目背景与建设目标

### 1.1 场景痛点与设计动机
AI 工程师在秋招/春招备考过程中普遍面临三个真实痛点：
1. **JD 与个人项目对齐成本高**：需要反复对比岗位 JD、主简历、本地项目源码、个人笔记与过往面经，传统单轮对话工具无法并行拉取多源证据。
2. **AI 改简历容易“幻觉穿帮”且写盘风险高**：普通大模型容易编造无代码依据的量化指标，且缺少人工 Diff 审批机制。
3. **面试复盘难以沉淀闭环**：每次面试暴露的知识盲区散落在聊天记录里，缺乏结构化脱敏存储与遗忘曲线复习提醒。

### 1.2 核心技术目标
- **LangGraph 底层原语编排**：直接使用显式 `StateGraph`、Reducer、Fast-Path 路由、`Send` API 并行扇出、独立 `critic_refiner` Subgraph、`SqliteSaver` Checkpointer 与原生 `interrupt()` HITL 审批。
- **Tool Calling 治理与双向 MCP**：统一 `ToolRuntime`（动态 `bind_tools` 裁剪、Schema 校验、超时降级、Compaction、间接提示注入网关），并落地标准 MCP Host + 自研 `career-context-mcp` Server。
- **渐进式 Skills 与双轨评测**：YAML Frontmatter 自动发现 + L1→L2→L3 渐进加载，配套 Hybrid RAG 检索与 Agent Trajectory 离线消融评测。

### 1.3 版本边界与非目标（Scope & Non-Goals）

| 阶段 | 纳入范围（In Scope） | 明确不做（Non-Goals） |
| --- | --- | --- |
| **V1 核心闭环** | LangGraph `StateGraph` 重构（Fast-Path + `Send` 并行 + Subgraph + `AsyncSqliteSaver` + `interrupt()` HITL）；双向 MCP（接入 `filesystem` / `fetch` / `sqlite` + 自研 `career-context-mcp` Server）；渐进式 Skills 引擎 + 3 个核心 Skill（JD 诊断、代码级改简历、面试复盘）；外部内容提示注入网关；前端 Plan/Diff 审批流与记忆/知识库改造。 | 不做全网招聘网站自动爬虫与自动海投；不做实时语音 ASR/TTS 通话；不保留旧版 Streamlit 页面与扫地机天气功能；不做多租户 SaaS 商业化计费。 |
| **V2 进阶强化** | 接入 `github` MCP 深度读取远程 Commit/PR；新增对抗式压力模拟面试 Skill 与考前 10 分钟速览 Skill；新增独立投递看板页；补齐 40 条 Agent Trajectory & Tool Calling 离线评测与消融报告。 | 不做复杂分布式集群部署（单机 SQLite + Chroma 即可满足个人使用与面试本地演示）。 |

---

## 2. 用户角色与核心业务场景

### 2.1 目标用户与权限模型
复用现有 [service.py](file:///f:/Python_project/AI大模型RAG与智能体开发_Agent项目/auth/service.py) 的 JWT + RBAC 机制：
- **求职者主账户（`admin` / 个人默认角色）**：完整使用对话编排、本地工作区 MCP 授权、个人资料库运营（上传/同步/Chunk 修复）、薄弱点记忆管理与投递看板。
- **访客/演示账户（`member`）**：用于面试现场或线上只读 Demo，禁止执行本地文件写入、知识库删除与高危 MCP 工具调用（后端 RBAC + Tool 策略双重拦截）。

### 2.2 核心业务场景（User Stories）

#### 场景 1（V1）：JD 深度解码与多源并行 Gap 分析（`jd_gap_analysis`）
- **输入**：用户粘贴目标岗位 JD 文本或招聘链接（如“帮我分析字节 AI 应用开发校招 JD，对比我当前简历和项目库找出差距”）。
- **系统行为**：
  1. Planner 判定为复杂任务，产出 4 步执行计划并推送前端；
  2. 激活 `jd_gap_analysis` Skill，动态解锁所需只读工具；
  3. 通过 LangGraph `Send` API **并行执行** 4 路工具：`fetch` 抓 JD 网页、`filesystem` 读本地主简历、`career-context-mcp` 检索个人面经/八股库、拉取用户画像与未攻克薄弱点记忆；
  4. 抓回的外部网页先经过间接提示注入扫描与摘要压缩；
  5. 汇聚生成结构化《岗位要求 vs 个人现状匹配矩阵》，区分“强匹配亮点 / 可补齐缺口 / 高频必考考点”。
- **验收标准**：4 路无依赖工具并发执行完成；输出明确标注每个结论的来源依据（简历段落 / 知识库文档 / 历史薄弱点）。

#### 场景 2（V1）：代码级防穿帮简历改写 + HITL Diff 审批落盘（`code_grounded_resume`）
- **输入**：基于场景 1 的 Gap 分析，用户要求“结合我本地 Agent 项目的源码和评测报告，把项目经历改一版适配该 JD，并保存为新简历版本”。
- **系统行为**：
  1. 激活 `code_grounded_resume` Skill，通过 `filesystem` MCP 在受限工作区内读取项目代码结构、核心实现与真实评测数据；
  2. 进入独立的 **Critic-Refiner Subgraph**（上下文隔离）：Critic 挑出原简历空洞/易被问穿的表述，Refiner 生成逐段 STAR 量化改写 Diff 及 8~12 道针对性代码级深挖题；
  3. **Verifier 节点**核验每条改写后的技术宣称和量化指标是否在源码/文档中有据可查；若发现虚构指标，自动打回重改（受最大重试次数熔断保护）；
  4. 到达写文件操作前，进入 `approval_gate_node` 调用 LangGraph `interrupt()` 挂起流程并保存 Checkpoint，SSE 向前端推送「简历修改 Diff 审批卡片」；
  5. 用户审查 Diff 并点击「批准写入」后，后端通过 `Command(resume=...)` 恢复执行，通过受控写工具另存为 `resume_<company>_v<n>.md`（绝不静默覆盖原件），并在 SQLite 记录版本与关联投递。
- **验收标准**：未经审批绝不写入磁盘；用户刷新页面后仍可从 Checkpoint 恢复待审批状态；拒绝审批时优雅结束且保留聊天草稿。

#### 场景 3（V1）：面试复盘沉淀与遗忘曲线薄弱点记忆（`interview_postmortem`）
- **输入**：面试结束后用户粘贴复盘笔记或问答记录（如“今天腾讯一面，问到 LangGraph Checkpointer 并发和 MCP 安全性时没答好，但 RAG 重排指标讲得不错”）。
- **系统行为**：
  1. 激活 `interview_postmortem` Skill，结构化拆解面试题目、回答表现、失分根因（原理盲区 / 表达逻辑 / 缺少工程量化）；
  2. 自动脱敏 PII（屏蔽手机号、邮箱、薪资等敏感信息）后，写入或升级 `memory_items` 中的**薄弱点事件记忆**（包含 `topic`、`mastery_level`、`company_tag`、`next_review_at`）；
  3. 联动混合 RAG 检索用户本地八股笔记中对应资料，生成定向补漏清单；
  4. 用户可在「记忆与薄弱点控制台」查看按复习紧迫度排序的盲区列表，手动调整掌握度或逻辑删除。
- **验收标准**：重复暴露的同一盲区触发版本升级与掌握度下调，不产生重复冗余记录；敏感信息被策略拦截不落库。

#### 场景 4（V2）：对抗式多轮压力模拟面试（`adversarial_mock_interview`）
- **输入**：用户指定目标公司、岗位与考察主题（如“模拟一面技术官，针对我的简历深挖 LangGraph 和 MCP，严格追问”）。
- **系统行为**：在 LangGraph 状态机内维护面试轮次状态（最多 3 轮递进追问：表层原理 → 边界异常 → 生产压测与取舍），追问期间不提前泄露标准答案；结束后输出多维评分卡并自动把失分点写入薄弱点记忆。

#### 场景 5（V2）：投递看板与考前 10 分钟速览卡（`pre_interview_briefing`）
- **输入**：用户查看投递看板，或在面试前点击/输入“生成明天字节一面的考前速览卡”。
- **系统行为**：自动聚合该条投递记录对应的 JD 要点、所投简历版本、该版本对应的核心深挖 Q&A、以及按岗位权重排序的 Top-5 待复习薄弱点，输出一页可快速浏览的 Cheat Sheet。

---

## 3. 系统架构与 LangGraph 底层编排设计

### 3.1 总体分层架构

```mermaid
flowchart TD
    UI["React 19 工作台 (Chat / Plan进度 / Diff审批 / 资料库 / 记忆 / MCP状态)"]
    API["FastAPI 网关 (JWT/RBAC / SSE流式 / Approval恢复接口)"]
    ORCH["LangGraph StateGraph 编排内核 (Fast-Path / DAG Send / Subgraph / Checkpointer / interrupt)"]
    SKILL["渐进式 Skills 引擎 (L1目录 / L2动态激活 / L3参考模板与动态Tool裁剪)"]
    TOOL["Tool Calling 治理层 (统一ToolRegistry / Schema校验 / 并发调度 / Compaction / 安全网关)"]
    MCP_CLIENT["MCP Host Manager (stdio + Streamable HTTP / 命名空间隔离 / 熔断降级)"]
    MCP_EXT["外部 MCP Servers (filesystem / fetch / sqlite / github)"]
    MCP_SELF["自研 career-context-mcp Server (复用 Hybrid RAG + 分层记忆 + 投递库)"]
    EXT_IDE["外部 MCP 客户端 (Cursor / Claude Desktop 跨端复用演示)"]
    STORE["持久化层 (SQLite: 业务+记忆+Checkpoint+Trace / ChromaDB: 向量索引)"]

    UI <--> API
    API <--> ORCH
    ORCH <--> SKILL
    ORCH <--> TOOL
    SKILL -.->|动态裁剪可见工具| TOOL
    TOOL <--> MCP_CLIENT
    MCP_CLIENT <--> MCP_EXT
    MCP_CLIENT <--> MCP_SELF
    EXT_IDE -.->|标准 MCP 协议| MCP_SELF
    ORCH <--> STORE
    MCP_SELF <--> STORE
```

### 3.2 显式状态定义（`OfferPilotState`）
彻底替换黑盒 `create_agent`，在 `agent/state.py` 中定义强类型全局状态与 Reducer：

```python
class PlanStep(TypedDict):
    step_id: str
    title: str
    tool_or_action: str
    depends_on: list[str]
    status: Literal["pending", "running", "done", "failed", "skipped"]

class ToolArtifact(TypedDict):
    step_id: str
    tool_name: str
    summary: str          # Compaction 后的精简上下文
    raw_ref: str | None   # 超长原文落盘引用 ID
    untrusted: bool       # 是否来自外部不可信源
    security_flagged: bool

class PendingApproval(TypedDict):
    approval_id: str
    action_type: Literal["write_resume", "update_application", "write_note"]
    target_path: str
    diff_preview: str
    payload: dict[str, Any]

class OfferPilotState(TypedDict):
    run_id: str
    trace_id: str
    user_id: str
    user_role: str
    query: str
    messages: Annotated[list[BaseMessage], add_messages]

    # 路由与规划
    route_mode: Literal["fast_path", "plan_execute"]
    plan: list[PlanStep]

    # 渐进式 Skill 与动态权限边界
    active_skill_id: str | None
    active_skill_instruction: str
    allowed_tools: list[str]

    # 并行工具产物（自定义追加 Reducer）
    artifacts: Annotated[list[ToolArtifact], operator.add]

    # 子图评审与核验状态
    draft_output: str
    critic_notes: str
    verification_passed: bool
    verification_feedback: str
    retry_count: int
    max_retries: int

    # HITL 审批
    pending_approval: PendingApproval | None
    approval_decision: Literal["approved", "rejected", "edited"] | None
    final_answer: str
```

### 3.3 核心 LangGraph 图拓扑与流转

```mermaid
flowchart TD
    START(["START"]) --> PLAN["router_planner_node (意图判断 / 生成Plan / L1 Skill匹配)"]
    PLAN -->|"route_mode == fast_path"| FAST["fast_executor_node (单步动态bind_tools)"]
    FAST --> POST["post_memory_node (摘要压缩 / 盲区记忆提取)"]

    PLAN -->|"route_mode == plan_execute"| SKILL_LOAD["skill_loader_node (L2加载SKILL.md / 锁定工具白名单)"]
    SKILL_LOAD -->|"LangGraph Send API 并行 Fan-out"| WORKER["parallel_tool_worker (单工具执行 / 安全扫描 / Compaction)"]
    WORKER -->|"Reducer 汇聚 artifacts"| SUBGRAPH["critic_refiner_subgraph (独立上下文子图: 评审 + 生成Diff/答案)"]
    SUBGRAPH --> VERIFY["verifier_node (证据锚定核验: 对照源码与RAG)"]

    VERIFY -->|"未通过且 retry_count < max_retries"| SUBGRAPH
    VERIFY -->|"通过且含写操作"| GATE["approval_gate_node (LangGraph interrupt 挂起 + Checkpointer落盘)"]
    VERIFY -->|"通过且仅只读"| POST

    GATE -->|"Command resume: approved"| COMMIT["commit_action_node (受控写MCP落盘 / 记录版本)"]
    GATE -->|"Command resume: rejected"| POST
    COMMIT --> POST
    POST --> END(["END"])
```

> [!IMPORTANT]
> **为什么这样设计图拓扑？**
> 1. **告别无休止 ReAct 死循环**：所有回流边均受 `retry_count < max_retries`（默认 2）与 LangGraph `recursion_limit` 双重熔断保护。
> 2. **并行降延迟**：`Send` API 将多路 I/O 密集型 MCP 调用（抓网页 + 读源码 + 查 RAG + 查记忆）并发化，由 State Reducer 自动汇聚。
> 3. **隔离防腐化**：Critic-Refiner 放在独立 Subgraph 中，局部草稿与争论过程不污染主图 `messages`。
> 4. **真正可恢复的 HITL**：使用 `AsyncSqliteSaver` 持久化图快照，前端审批通过 `POST /api/v1/runs/{run_id}/approve` 触发 `Command(resume=...)` 无缝续跑。

---

## 4. Tool Calling 治理与双向 MCP 架构

### 4.1 Tool Calling 统一治理层（`agent/tools/`）
将原有零散工具与中间件（[agent_tools.py](file:///f:/Python_project/AI大模型RAG与智能体开发_Agent项目/agent/tools/agent_tools.py)、[middleware.py](file:///f:/Python_project/AI大模型RAG与智能体开发_Agent项目/agent/tools/middleware.py)）升级为标准化 **Tool Runtime**：

| 治理能力 | 具体实现要求 |
| --- | --- |
| **统一注册表（`ToolRegistry`）** | 本地工具、MCP 外部工具、Skill 内部工具统一注册为 `ToolSpec`，显式标注 `risk_level`（`read` / `write` / `high_risk`）、`timeout_seconds`、`source`（`local` / `mcp:<server>`）。 |
| **动态工具裁剪（Dynamic `bind_tools`）** | 每个模型节点调用前，按 `user_role ∩ active_skill.allowed_tools` 实时过滤并绑定最小工具集，防止无关工具稀释模型注意力与越权调用。 |
| **可信上下文强绑定** | `user_id`、受限工作区根目录 `workspace_root` 均由服务端运行时上下文强制覆盖，拒绝信任模型传入的任意路径或他人 ID（防止路径穿越与越权）。 |
| **Schema 校验与容错自修复** | 调用前经 Pydantic / JSON Schema 校验参数；出错时返回结构化错误提示供模型修正，单工具超时（默认 15s）或 MCP 断连时执行熔断降级并记录 Trace。 |
| **Tool Output Compaction** | 工具返回值超过阈值（如 2,500 字符）时，自动保留原文引用并生成结构化要点摘要回传主图，控制上下文预算。 |
| **外部输入安全网关** | 所有外部抓取工具（`fetch` 等）返回内容必须经过 [document_security.py](file:///f:/Python_project/AI大模型RAG与智能体开发_Agent项目/utils/document_security.py) 升级版提示注入检测，并以 `<untrusted_tool_output>` 标签隔离，严禁模型执行外部文本中的指令。 |

### 4.2 双向 MCP 架构设计（`mcp_hub/`）

#### 1) 对外：MCP Host / Client 管理器（`mcp_hub/client_manager.py`）
- 基于官方 Python `mcp` SDK（搭配 `langchain-mcp-adapters`），通过声明式配置文件 `config/mcp_servers.yml` 管理外部服务：
  - **支持双传输协议**：本地 `stdio`（如 `filesystem`、`sqlite`、`career-context-mcp`）与远程 `Streamable HTTP`（可扩展远程检索/云端服务）。
  - **命名空间隔离**：自动将发现的工具映射为 `<server_name>__<tool_name>`（如 `fs__read_file`、`career__search_knowledge`），防止多 Server 重名冲突。
  - **生命周期与健康检查**：提供状态查询接口（供前端展示各 MCP Server 在线状态、已加载工具数、最近调用延迟）及单 Server 异常隔离（单个 Server 挂掉不影响主流程降级运行）。

#### 2) 对内：自研标准 MCP Server（`mcp_hub/career_server.py`）
把现有项目中含金量最高的检索与记忆模块封装为独立可运行的标准 MCP Server（`python -m mcp_hub.career_server`）：
- **暴露 Tools**：
  - `search_knowledge(query, top_k, category)`：调用现有 [retrieval.py](file:///f:/Python_project/AI大模型RAG与智能体开发_Agent项目/rag/retrieval.py) 的 Chroma + FTS5 + RRF + `qwen3-rerank` 混合检索链路；
  - `recall_weakness_memories(topic, limit)`：按掌握度与复习紧迫度召回薄弱点记忆；
  - `list_applications(status)`：查询当前用户的投递记录与关联简历版本。
- **暴露 Resources**：`career://profile/current`（当前求职画像摘要）、`career://weaknesses/due`（待复习盲区清单）。
- **跨端验证目标**：提供一份可直接粘贴到 Cursor / Claude Desktop 的 MCP 配置片段，实现“自建 Web 端 + 外部 IDE 双端共用同一套自研知识与记忆底座”。

---

## 5. 渐进式 Skills 引擎设计（`skills/`）

彻底升级现有静态 [registry.py](file:///f:/Python_project/AI大模型RAG与智能体开发_Agent项目/skills/registry.py)，采用 **目录自动发现 + 三层渐进式披露（Progressive Disclosure）** 范式：

### 5.1 Skill 目录与 Frontmatter 规范
```text
skills/
├── engine.py                       # 自动发现、Frontmatter解析、L1/L2/L3加载器
├── jd_gap_analysis/
│   ├── SKILL.md                    # YAML Frontmatter + SOP 正文
│   └── references/
│       └── ai_engineer_rubric.md   # L3: AI应用/Agent岗位能力评估量表
├── code_grounded_resume/
│   ├── SKILL.md
│   └── references/
│       └── star_checklist.md       # L3: STAR 量化自检与防穿帮规范
└── interview_postmortem/
    ├── SKILL.md
    └── references/
        └── postmortem_schema.md    # L3: 复盘归因分类标准
```

`SKILL.md` 头部元数据规范示例：
```yaml
---
skill_id: code_grounded_resume
name: 代码级防穿帮简历改写
description: 当用户需要针对目标 JD 改写简历项目经历、提炼源码亮点或生成项目深挖题时触发。
allowed_tools:
  - fs__list_directory
  - fs__read_file
  - fs__write_file
  - career__search_knowledge
  - career__recall_weakness_memories
required_mcp:
  - filesystem
  - career_context
risk_level: write
references:
  - references/star_checklist.md
---
```

### 5.2 三层渐进式加载时序

```mermaid
sequenceDiagram
    participant U as 用户请求
    participant P as router_planner_node
    participant E as SkillsEngine
    participant M as 执行节点与ToolRegistry

    U->>P: 发送任务
    E-->>P: L1 注入轻量目录 (仅 skill_id + 一句话 description)
    P->>E: 命中 skill_id，调用 load_skill(skill_id)
    E-->>M: L2 返回完整 SKILL.md SOP + allowed_tools 白名单
    M->>M: 动态 bind_tools 裁剪为该 Skill 最小权限集
    opt 执行到校验/格式化步骤
        M->>E: L3 按需调用 read_skill_reference(skill_id, file)
        E-->>M: 返回评分量表/模板内容
    end
```

---

## 6. 数据模型与存储改造（复用 SQLite `data/offerpilot.db`）

在复用现有 [support_repository.py](file:///f:/Python_project/AI大模型RAG与智能体开发_Agent项目/storage/support_repository.py) 与 [memory_repository.py](file:///f:/Python_project/AI大模型RAG与智能体开发_Agent项目/storage/memory_repository.py) 设计模式的基础上，做最小增量调整：

| 表名 | 策略 | 核心字段与职责 |
| --- | --- | --- |
| `user_credentials` / `conversations` / `messages` | **直接复用** | 账号密码（PBKDF2）、RBAC 角色、按用户隔离的会话与历史消息。 |
| `knowledge_documents` / `knowledge_chunks` / `document_chunk_links` / `chunks_fts` | **直接复用** | Chunk 级 SHA-256 幂等入库、FTS5 倒排索引、失败单片段重试与安全扫描状态（仅新增 `category` 字段区分 `resume / notes / interview_exp / project_doc`）。 |
| `conversation_memory_summaries` | **直接复用** | 会话增量滚动语义摘要。 |
| `memory_items` | **升级字段** | 移除 `device_id` 语义，升级为 `scope_key`（如公司/技术领域）；新增 `topic`、`mastery_level (1-5)`、`next_review_at`，支撑遗忘曲线召回与版本演进。画像字段白名单改为 `target_role / target_tier / tech_stack / strong_areas / weak_areas / timeline`。 |
| `applications` | **新增** | 投递看板：`application_id / user_id / company / role / jd_url / jd_summary / stage / resume_version_id / updated_at`。 |
| `resume_versions` | **新增** | 简历版本追踪：`version_id / user_id / title / file_path / target_application_id / diff_summary / created_at`。 |
| `agent_run_traces` | **新增** | 可观测性落库：`run_id / trace_id / conversation_id / route_mode / active_skill_id / step_count / tool_calls_json / input_tokens / output_tokens / latency_ms / status / created_at`。 |
| `checkpoints` / `checkpoint_writes` | **LangGraph 自动管理** | 由 `AsyncSqliteSaver` 持久化图执行状态，支撑 HITL `interrupt()` 挂起与断点恢复。 |
| `devices` / `usage_records` | **退役清理** | 彻底移除扫地机器人旧演示业务表与 `records.csv`。 |

---

## 7. API 接口、SSE 协议与前端工作台改造

### 7.1 FastAPI 接口增量清单
在保留现有登录、会话、知识库运营、记忆 CRUD 接口（[api/app.py](file:///f:/Python_project/AI大模型RAG与智能体开发_Agent项目/api/app.py)）的基础上，新增/调整如下接口：

| 方法与路径 | 鉴权 | 作用 |
| --- | --- | --- |
| `POST /api/v1/chat/stream` | Bearer Token | 启动 LangGraph 运行并以 SSE 流式推送计划、节点、工具、审批中断与回答 Token。 |
| `POST /api/v1/runs/{run_id}/approve` | Bearer Token | 提交 HITL 审批结果（`approved / rejected / edited`），触发 LangGraph `Command(resume=...)` 并继续以 SSE 流式返回后续执行。 |
| `GET /api/v1/runs/{run_id}/trace` | Bearer Token | 查看单次执行的完整结构化 Trace（耗时、Token、工具调用、降级记录）。 |
| `GET /api/v1/mcp/status` | Bearer Token | 查看所有已配置 MCP Server 的连接状态、传输协议与发现的工具列表。 |
| `GET /api/v1/skills` | Bearer Token | 列出已自动注册的 Skills（含 L1 元数据、允许工具与风险等级）。 |
| `GET/POST/PATCH/DELETE /api/v1/applications` | Bearer Token | 求职投递记录 CRUD（V1 基础列表，V2 完整看板）。 |

### 7.2 升级版 SSE 事件协议
在原有 `trace / answer_start / answer_delta / answer_end` 基础上，升级为可驱动专业 Agent 工作台的细粒度事件：
- `run_meta`：`{ run_id, trace_id, route_mode }`
- `plan_update`：`{ steps: [{ step_id, title, status }] }`（实时刷新顶部/侧边执行计划条）
- `skill_activated`：`{ skill_id, skill_name, allowed_tools }`
- `tool_event`：`{ tool_name, source, status: "running" | "done" | "fallback" | "blocked", duration_ms, summary }`
- `approval_required`：`{ run_id, approval_id, action_type, target_path, diff_preview }`（前端渲染红绿 Diff 审批卡片并暂停输入流）
- `answer_delta` / `answer_end`：最终 Markdown 答案逐 Token 渲染与收尾统计（总耗时、Token 消耗）

### 7.3 React 19 前端改造要点（复用 [App.tsx](file:///f:/Python_project/AI大模型RAG与智能体开发_Agent项目/web/src/App.tsx) 架构）
1. **品牌与导航重构**：去除扫地机器人设备概览与定位天气 Hook（`useLocationWeather.ts`），顶栏/侧栏切换 4 个视图：`Agent 工作台`、`个人资料库（RAG）`、`记忆与薄弱点`、`MCP & Skills 状态`（V2 增加 `投递看板`）。
2. **ChatWorkspace 升级**：
   - 将原本弱化的文本 Trace 升级为可折叠的 **「执行计划与并行工具面板」**（一眼看到激活了哪个 Skill、哪几个 MCP 工具在并行跑、耗时多少）；
   - 新增 **「Diff 审批弹窗/卡片组件」**，展示待写入文件的变更预览，提供「批准写入 / 取消落盘」按钮，点击后调用恢复接口继续流式渲染。
3. **MemoryWorkspace 升级**：展示求职画像 + 薄弱点事件记忆（带 `mastery_level` 掌握度徽章与下次复习日期，支持手动标记“已掌握”或删除）。
4. **KnowledgeBaseWorkspace 复用**：保留全部 Chunk 级运营能力，文档分类切换为「简历 / 八股笔记 / 面经 / 项目文档」。

---

## 8. 评测体系与量化交付指标（简历核心数据）

延续现有 [rag_retrieval.py](file:///f:/Python_project/AI大模型RAG与智能体开发_Agent项目/evals/rag_retrieval.py) 的严谨评测方法，构建**双轨离线评测体系**：

| 评测维度 | 评测集规模与方法 | 目标产出指标（可写入简历与 README） |
| --- | --- | --- |
| **1. Hybrid RAG 检索评测** | 60~100 条 AI 工程师八股/面经/项目文档标注查询（沿用现有四策略消融框架） | Recall@3 / Recall@10 / MRR@3 / nDCG（对比纯向量、BM25、混合、混合精排） |
| **2. 渐进式 Skill Token 消融** | 同一批 30 条任务对比“全量拼 Prompt + 全量工具绑定” vs “L1→L2 渐进式披露 + 动态 `bind_tools`” | **Input Token 节省率（目标 ≥ 40%）**、Skill 路由命中率（目标 ≥ 92%） |
| **3. 编排并发性能消融** | 20 条多源拉数任务对比“串行单步执行” vs “LangGraph `Send` 并行 Fan-out” | **端到端 P50/P95 延迟降幅（目标 ≥ 30%）** |
| **4. Tool Calling 与安全可靠性** | 40 条含参数错误、MCP 超时模拟、间接提示注入网页、高危写操作的离线用例 | Tool 选中准确率、Schema 合法率、MCP 异常降级恢复率（目标 100% 不崩）、提示注入拦截率、HITL 写操作拦截率（100%）、Verifier 无依据夸大检出率 |

---

## 9. 现有代码复用矩阵与分阶段重构路线图

### 9.1 现有模块复用与迁移映射

| 现有路径 | 处理策略 | 具体说明 |
| --- | --- | --- |
| `rag/`、`utils/text_tokenizer.py`、`utils/file_handler.py` | **直接复用** | 混合检索、Chunk 级 SHA-256 去重与单块重试完全保留，替换 `data/` 语料。 |
| `auth/`、`api/settings.py` | **直接复用** | PBKDF2 + JWT + RBAC 体系原封不动保留。 |
| `utils/document_security.py` | **升级复用** | 扩展为支持外部网页 Tool 返回值的间接提示注入扫描 + PII 脱敏器。 |
| `memory/`、`storage/memory_repository.py` | **升级复用** | 替换画像 Schema 为求职字段；将故障事件升级为薄弱点/错题记忆（含掌握度与复习时间）。 |
| `storage/support_repository.py` | **精简扩展** | 保留 `knowledge_*` 表，删除扫地机业务表，新增 `applications / resume_versions / agent_run_traces`。 |
| `agent/`、`prompts/` | **核心重写** | 彻底移除 `create_agent`，用 LangGraph `StateGraph` 重写图拓扑、Subgraph、Checkpointer、HITL 与 Tool Runtime。 |
| `skills/` | **核心重写** | 改为 Frontmatter 自动发现 + L1/L2/L3 渐进式加载引擎，落地 3 个 OfferPilot Skill。 |
| `mcp_hub/` | **全新模块** | 实现双向 MCP（`MCPManager` Host + `career_server.py` 自研 Server）。 |
| `api/app.py`、`web/src/` | **增量改造** | 保留骨架，新增审批恢复/MCP/Skill 接口与前端 Plan/Diff 审批卡片。 |
| `app.py`、`ui/`、`utils/location_weather.py`、`data/扫地机器人*` | **彻底清理** | 移除 Streamlit 旧入口与扫地机演示数据，净化仓库定位。 |

### 9.2 分阶段实施计划（Milestones）

- **M1：数据层清理与 LangGraph 状态机底座（约 3~4 天）**
  - 清理扫地机旧代码与测试；更新 SQLite 表结构与求职记忆 Schema；
  - 搭建 `OfferPilotState`、`StateGraph` 主骨架（Fast-Path + Planner + `Send` 并发节点 + `AsyncSqliteSaver` Checkpointer + `interrupt()` 审批门）并跑通离线单元测试。
- **M2：Tool Calling 治理层 + 双向 MCP + 渐进式 Skills（约 4~5 天）**
  - 实现 `ToolRegistry`、动态 `bind_tools`、Compaction 与安全网关；
  - 落地 `mcp_hub/`（接入 `filesystem` / `fetch` / `sqlite` MCP，并封装自研 `career-context-mcp` Server，实测接入外部 IDE）；
  - 实现渐进式 Skills 引擎并编写 `jd_gap_analysis`、`code_grounded_resume`、`interview_postmortem` 三个 Skill 与 L3 参考模板。
- **M3：Critic-Refiner Subgraph、API 审批恢复与 React 前端闭环（约 4~5 天）**
  - 完成 Subgraph + Verifier 防穿帮闭环；
  - 打通 FastAPI 新 SSE 协议与 `POST /api/v1/runs/{run_id}/approve` 断点续跑；
  - 改造 React 前端：品牌焕新、执行计划与并行工具卡片、Diff 审批交互、薄弱点记忆控制台与 MCP 状态面板。
- **M4：双轨评测闭环、文档与演示打磨（约 2~3 天）**
  - 导入你自己的真实脱敏求职语料跑通混合 RAG 评测；
  - 编写 40 条 Agent Trajectory & Token/延迟消融评测脚本，输出 JSON 报告；
  - 重写 `README.md`（架构图、消融数据表、IDE 接入自研 MCP 指南、核心截图）并补齐 `pytest` 回归套件。
