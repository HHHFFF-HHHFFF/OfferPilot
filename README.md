# OfferPilot

**基于 LangGraph `StateGraph` 与双向 MCP 构建的多智能体求职辅助工作台**，聚焦 **JD 深度诊断、有据可查的简历定向优化、面试复盘与遗忘曲线薄弱点复训**，同时提供个人混合 RAG 知识库与投递进度看板。

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-StateGraph%20%7C%20HITL-1C3C3C)
![MCP](https://img.shields.io/badge/MCP-Host%20%26%20Server-0F766E)
![FastAPI](https://img.shields.io/badge/FastAPI-SSE%20%7C%20JWT%2FRBAC-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19%20%7C%20TypeScript-61DAFB?logo=react&logoColor=black)
![Tests](https://img.shields.io/badge/pytest-48%20passed-16A34A)

---

## 一、项目定位与核心场景

在准备技术岗求职时，通用对话工具往往存在三个实际痛点：**缺少个人简历与项目上下文**、**改写简历时容易编造无法自圆其说的指标**、**面试复盘聊完即散无法持续追踪**。OfferPilot 围绕这些问题，把编排控制、工具治理、知识检索与人工审批整合成一套可在本地长期运行的个人求职工作台：

| 核心场景 | 解决的问题 | 关键工程实现 |
| --- | --- | --- |
| **JD 深度诊断** | 岗位要求细碎，人工对照简历与笔记效率低 | 通过 LangGraph `Send` 并发拉取 JD 网页、主简历、知识库与历史薄弱点，输出匹配度与缺口清单 |
| **有据可查的简历优化** | 模型容易夸大指标或直接改坏主简历原件 | 独立子图生成候选改写稿与 Unified Diff，经 Verifier **Fail-Closed 核验**与**人工审批**后另存新版 |
| **面试复盘与复训** | 面试卡壳点复盘完就忘，容易重复踩坑 | 自动 PII 脱敏并归因薄弱点，按掌握度（1–5 级）写入带**遗忘曲线**（1/3/7/14/30 天）的记忆库 |
| **投递与知识运营** | 面经笔记零散、投递阶段与对话上下文割裂 | 混合 RAG 个人资料库 + 投递看板一键发起任务 + 可跨 IDE 复用的自研 `career-context-mcp` Server |

---

## 二、核心编排架构（LangGraph `StateGraph`）

为了避免高层黑盒代理（如 `create_agent`）在复杂任务中出现工具盲目重试、上下文膨胀、写操作不可中断等问题，编排层直接使用 **LangGraph 底层 `StateGraph` 原语**构建显式状态机，按任务复杂度区分 **Fast-Path** 与 **Plan-and-Execute** 两条执行路径：

```mermaid
flowchart LR
    Q(["用户请求"]) --> P["Planner 路由<br/>(L1 Skill 目录)"]
    P -->|简单查询| F["Fast-Path<br/>单步只读工具"] --> M(["记忆沉淀与 SSE 输出"])
    P -->|复杂任务| S["Skill 加载<br/>(L2 SOP + 白名单)"]
    S -->|Send 并行扇出| W["多路工具并发拉数<br/>(注入扫描 + 压缩)"]
    W -->|Reducer 汇聚| C["Critic-Refiner<br/>独立子图"]
    C --> V["Verifier 核验<br/>(有上限重试)"]
    V -.->|未通过且未达上限| C
    V -->|高危写操作且过审| H["HITL interrupt()<br/>SqliteSaver 挂起"] --> M
    V -->|只读或 Fail-Closed 拦截| M
```

各核心编排原语的职责与对应实现如下：

| 编排机制 | 解决的工程问题 | 代码实现 |
| --- | --- | --- |
| **显式 `OfferPilotState` + Reducer** | 并行分支回写状态不互相覆盖，全链路字段类型可审计 | [agent/state.py](agent/state.py)（`add_messages`、`operator.add`） |
| **Fast-Path / Plan-Execute 双路径** | 查投递进度、简单概念问答直接单步返回，避免为轻量请求付出多节点延迟 | [agent/graph.py](agent/graph.py)（`router_planner_node`、`fast_executor_node`） |
| **`Send` 动态并行扇出** | JD 诊断与简历优化需同时读取多路数据源，通过 `Send` 并发调度降低串行等待 | [agent/graph.py](agent/graph.py)（`fan_out_tools`、`parallel_tool_worker`） |
| **独立 `Critic-Refiner` Subgraph 与分级治理** | 高风险写盘（简历改写）执行完整 Critic 挑刺 + Refiner 生成 + LLM/规则双核验，只读分析直出流式生成并跳过阻塞式前置调用，兼顾首字延迟与强模型推理自由度 | [agent/subgraphs/critic_refiner.py](agent/subgraphs/critic_refiner.py) |
| **`SqliteSaver` + 原生 `interrupt()`** | 高危文件写入前挂起图执行并持久化快照，即便后端重启也可通过 `Command(resume=...)` 续跑 | [agent/graph.py](agent/graph.py) · [agent/orchestrator.py](agent/orchestrator.py) |

---

## 三、双向 MCP 集成与渐进式 Skills

### 1. 双向 MCP（Host + 自研 Server）

系统基于官方 Python `mcp` SDK 构建了声明式 MCP Host（[mcp_hub/client_manager.py](mcp_hub/client_manager.py)），支持 `stdio` 与 `Streamable HTTP` 传输协议、动态 `tools/list` 发现与 `namespace__tool` 命名空间隔离，同时将本地三大能力封装为标准 MCP Server（配置文件见 [config/mcp_servers.yml](config/mcp_servers.yml)）：

| MCP Server | 命名空间 | 暴露能力（Tools / Resources） | 安全边界 |
| --- | --- | --- | --- |
| `career_context` | `career__*` | `search_knowledge`、`recall_weakness_memories`、`list_applications` + 2 个 MCP Resources | 强制绑定可信 `user_id`，防止跨用户越权读取 |
| `filesystem` | `fs__*` | `list_workspace_files`、`read_workspace_file`、`write_workspace_file` | 路径沙箱防 `../` 穿越；禁止覆盖主简历 `resume_master.md` |
| `fetch` | `web__*` | `fetch_webpage` | 内网 IP / 回环地址 SSRF 拦截；输出经提示注入扫描与长度压缩 |

> **传输模式说明**：为兼顾本地单机交互低延迟，主工作台 `ToolRuntime` 默认以进程内直调（`use_mcp_transport=False`）复用同一套工具处理器与安全守卫；开启 `use_mcp_transport=True` 或通过 `MCPClientManager` 探测及外部 IDE 接入时，则走完整的 `stdio` JSON-RPC 2.0 子进程通信。

`career-context-mcp` 可直接接入 **Cursor** 或 **Claude Desktop**，实现个人知识库与薄弱点记忆的跨 IDE 复用：

```json
{
  "mcpServers": {
    "offerpilot-career-context": {
      "command": "python",
      "args": ["-m", "mcp_hub.career_server"],
      "cwd": "/path/to/OfferPilot",
      "env": {
        "OFFERPILOT_DB_PATH": "/path/to/OfferPilot/data/offerpilot.db",
        "PYTHONIOENCODING": "utf-8"
      }
    }
  }
}
```

### 2. 渐进式 Skills 加载（L1 → L2 → L3）

如果把所有场景的长篇 Prompt 和全量工具一次性塞给模型，不仅浪费上下文 Token，还会明显提高误调工具的概率。[skills/engine.py](skills/engine.py) 通过扫描 `skills/*/SKILL.md` 的 YAML Frontmatter，实现了三级按需披露与动态权限裁剪：

```mermaid
flowchart LR
    L1["L1 轻量目录<br/>(仅 ID/名称/触发条件，294 字符)"] --> HIT{"Planner 命中 Skill"}
    HIT --> L2["L2 按需加载<br/>完整 SKILL.md SOP + 工具白名单"]
    L2 --> ACL["ToolRuntime 动态裁剪<br/>可见工具 = RBAC ∩ Skill 白名单"]
    ACL --> L3["L3 按需读取<br/>references/ 评分量表与清单"]
```

内置三个技能模块，新增场景只需按目录约定放入 `SKILL.md` 即可自动发现：
- `jd_gap_analysis`（岗位匹配诊断）：绑定只读工具与 `references/ai_engineer_rubric.md`。
- `code_grounded_resume`（简历定向优化）：绑定工作区只读 + 受审批写入工具与 `references/star_checklist.md`。
- `interview_postmortem`（面试复盘总结）：绑定知识库/薄弱点工具与 `references/postmortem_schema.md`。

---

## 四、工具安全治理与 Fail-Closed 人工审批

在涉及外部网页抓取与本地简历写盘的场景下，系统坚持 **Fail-Closed（宁可拒绝执行，绝不捏造或静默落盘）** 原则：

```mermaid
flowchart LR
    GEN["Refiner 输出<br/>严格提取 markdown 块"] -->|缺失或模型不可用| STOP1["直接停止<br/>不生成审批卡"]
    GEN -->|有效简历正文 + SHA256| VER["Verifier 核验<br/>直接审查待写正文"]
    VER -->|重试耗尽仍未通过| STOP2["阻断审批门<br/>Fail-Closed"]
    VER -->|核验通过| GATE["interrupt() 挂起<br/>展示 Diff 与证据源"]
    GATE -->|批准/编辑后复核| SAVE["安全另存新版本<br/>主简历只读保护"]
```

四道具体防线如下（实现见 [agent/tools/runtime.py](agent/tools/runtime.py)、[utils/document_security.py](utils/document_security.py) 与 [agent/graph.py](agent/graph.py)）：

1. **工具调用治理（`ToolRuntime`）**：所有工具经过 Pydantic Schema 校验、可信 `user_id` 运行时强制注入（不信任模型传入的身份参数）、`ThreadPoolExecutor` 超时熔断降级、RBAC 与 Skill 白名单交集裁剪。
2. **外部内容净化网关**：外部网页与不可信工具输出先经过间接提示注入规则扫描、PII 脱敏（手机号 / 邮箱 / 证件号 / 常见 API Token）和最大字符压缩，再以 `<untrusted_tool_output>` 边界包裹送入上下文。
3. **简历生成与核验强绑定**：模型离线或未输出完整 ` ```markdown ` 代码块时绝不拼接写死模板经历；Verifier 直接核验 `pending_approval["content"]` 并写入 `content_hash` 与 `verification_mode`（区分 `llm_and_rule` 与 `rule_only`）；重试耗尽仍未通过时直接阻断进入审批门。
4. **落盘完整性与二次编辑复核**：审批通过后在 `commit_action_node` 再次核对内容哈希；若用户在审批时做了二次编辑，会重新触发证据规则校验，通过后才写入新版本文件并留存版本记录。

---

## 五、混合 RAG 检索与分层记忆体系

### 1. 混合 RAG 检索与幂等入库

知识库模块（[rag/retrieval.py](rag/retrieval.py)、[rag/knowledge_service.py](rag/knowledge_service.py)）面向个人面经、项目笔记与技术文档（支持 `.md` / `.txt` / `.pdf`），兼顾精确关键词（如框架名、报错码）与语义召回：

```mermaid
flowchart LR
    DOC["上传/同步文档"] --> ING["注入扫描 + 分块<br/>Chunk 级 SHA-256 幂等入库"]
    ING --> VEC["Chroma 向量检索"]
    ING --> FTS["SQLite FTS5 BM25"]
    VEC --> RRF["RRF 倒数排名融合"]
    FTS --> RRF
    RRF --> RR["qwen3-rerank 精排<br/>(异常自动降级)"]
```

- **幂等增量运营**：每个 Chunk 计算 SHA-256 哈希去重，支持单文档/单片段状态追踪与失败重试，避免重复向量化开销。
- **优雅降级**：未配置在线 Embedding / Rerank Key 或精排服务抖动时，自动回退至本地 FTS5 BM25 与融合顺序，保证主链路不中断。

### 2. 分层记忆与遗忘曲线复习

持久化存储统一落在本地 SQLite（[storage/memory_repository.py](storage/memory_repository.py)、[memory/profile_extractor.py](memory/profile_extractor.py)）：

| 记忆层次 | 存储内容 | 更新与衰减策略 |
| --- | --- | --- |
| **工作记忆（会话级）** | 最近 N 轮对话 + 增量滚动摘要 | 超过窗口长度时自动压缩旧对话为滚动摘要，多轮追问实时注入 |
| **项目演进记忆（项目级）** | 按 `project:{project_id}` 隔离的 JD 要求、差距、简历策略与面试进展 | 同项目下多会话完成后自动增量合并升级版本（`v1→v2`），新开会话自动共享，跨项目严格隔离 |
| **求职画像记忆（全局级）** | 目标岗位、意向城市、技术栈等低敏事实 | 严格分隔符与停用词防误提取，支持版本覆盖与用户手动编辑 |
| **薄弱点情景记忆（全局级）** | 面试失分主题、公司标签、根因摘要 | PII 脱敏入库；重复暴露自动降低 `mastery_level`（1–5），按 **1 / 3 / 7 / 14 / 30 天**动态计算 `next_review_at` |

---

## 六、通用双协议模型层与全栈工作台

- **通用模型客户端（[model/llm_client.py](model/llm_client.py)）**：不绑定单一厂商，支持在前端设置页自由配置任意兼容端点（DeepSeek、OpenAI、通义千问等），同时兼容 **`/chat/completions`** 与 **OpenAI `/responses`** 双协议；采用连接超时（10s）与可配置读取超时（15–300s，默认 90s）分离策略，支持多模态图片上传（`image_url` / `input_image`）与一键连通性测试。
- **后端与前端工作台（[api/app.py](api/app.py) · [web/](web/)）**：FastAPI 提供 JWT/RBAC 鉴权、SSE 实时流式推送（包含思考轮次计时、Skill 激活、工具状态与审批挂起事件）及 Run Trace 审计查询；前端使用 React 19 + TypeScript + Vite，涵盖对话编排工作台、投递看板（支持卡片一键跳转诊断/改简历/复盘）、记忆与薄弱点复训、个人资料库运营、MCP 与 Skills 状态面板以及模型运行设置。

---

## 七、离线基准评测与边界说明

项目提供 **48 条离线 `pytest` 单元测试**（无需外部 API Key 即可全量通过）及可复现的离线消融评测脚本（[evals/agent_trajectory.py](evals/agent_trajectory.py)），最新实测结果如下：

| 评测维度 | 评测口径（明确范围） | 实测结果 |
| --- | --- | --- |
| **单元测试套件** | `tests/` 全链路离线回归（编排、Fail-Closed、真流式 SSE、项目跨会话记忆演化、MCP、Skills、RAG、API） | **48 / 48 (100%)** |
| **离线规则路由 & Skill 触发** | `_fallback_plan` 在 20 条意图用例（[evals/agent_cases.json](evals/agent_cases.json)）上的命中率 | **100.0%** (20 / 20) |
| **渐进式 Skill 字符节省** | L1 轻量目录（294 字符）vs 全量 `SKILL.md` 正文拼接（1,997 字符） | **85.28%** |
| **4 路本地只读工具并发对比** | 真实 `ToolRuntime` 执行文件/记忆/量表 4 路只读工具（5 轮均值，无 sleep 模拟） | **17.92 ms → 9.82 ms (-45.2%)** |
| **间接提示注入拦截** | `sanitize_external_tool_output` 在 5 条中英文注入样本上的检出率 | **100.0%** (5 / 5) |
| **高危写操作守卫** | 未审批、member 越权、覆盖 `resume_master.md`、`../` 路径穿越（4 用例，磁盘零篡改） | **100.0%**（`blocked=2`, `fallback=2`） |
| **Verifier 确定性防穿帮规则** | `_check_unverified_numeric_claims` 在 4 组正负样本上的检出准确率 | **100.0%** (4 / 4) |

> **评测边界说明**：
> - 上表数据均为本地确定性离线基准，不包含在线大模型语义路由准确率与公网 HTTP 抓取波动；
> - 如需评测真实在线模型的端到端路由或混合 RAG 检索指标，请配置 API Key 后运行 `python -m rag.vector_store` 与 `python -m evals.rag_retrieval`。

---

## 八、快速开始

### 1. 环境准备

需要 Python 3.10+、Node.js 20+ 与 `pnpm`：

```powershell
pip install -r requirements.txt
```

### 2. 配置环境变量（PowerShell）

```powershell
# 必填：至少 32 位随机 JWT 密钥
$env:APP_JWT_SECRET = "replace-with-a-random-secret-key-at-least-32-chars"

# 可选：首次启动初始化演示账户密码
$env:APP_DEMO_PASSWORD = "OfferPilot2026"

# 可选：接入在线模型（也可以启动后在前端「模型与个人设置」页面可视化配置并测试连接）
$env:DASHSCOPE_API_KEY = "your_api_key"
```

### 3. 启动前后端服务

```powershell
# 一键启动后端 (8000) + 前端 (5173)
.\scripts\start_dev.ps1
```

或手动分别启动：

```powershell
# 后端 FastAPI 服务
python -m uvicorn api.main:app --reload --host 127.0.0.1 --port 8000

# 前端 React 工作台
cd web
pnpm install
pnpm dev
```

### 4. 默认账户与个人数据替换

| 账户 ID | 角色 | 权限范围 |
| --- | --- | --- |
| `candidate` | `admin` | 完整权限：对话编排、HITL 简历写盘审批、知识库运营、模型设置、投递与记忆管理 |
| `demo` | `member` | 只读演示：可发起对话与查看记录，后端 RBAC 自动拦截知识库运营、配置修改与磁盘写入 |

- **替换主简历**：直接编辑 [data/workspace/resume_master.md](data/workspace/resume_master.md)（审批落盘只会另存为新版本文件，不会覆盖原件）。
- **导入面经与笔记**：将 `.md` / `.txt` / `.pdf` 放入 `data/knowledge_base/`，或在前端「个人资料库运营」页面上传同步。

### 5. 测试与评测命令

```powershell
# 运行全部 48 条离线单元测试
python -m pytest -v

# 运行 Agent 编排与工具治理离线消融评测
python -m evals.agent_trajectory

# 同步向量库并运行混合 RAG 评测（需配置在线 Embedding / Rerank Key）
python -m rag.vector_store
python -m evals.rag_retrieval
```

---

## 九、目录结构

```text
├── agent/          # LangGraph StateGraph 编排图、Critic-Refiner 子图、ToolRuntime 治理层
├── mcp_hub/        # MCP Host 管理器 + career / filesystem / fetch 三个标准 MCP Server
├── skills/         # 渐进式 Skills 引擎与 jd_gap_analysis / code_grounded_resume / interview_postmortem
├── model/          # 通用双协议大模型客户端（chat/completions & responses）与运行时配置管理
├── rag/            # 混合检索（Chroma + SQLite FTS5 + RRF + Rerank）与 Chunk 级幂等入库
├── memory/         # 增量滚动摘要、低敏求职画像与遗忘曲线薄弱点提取
├── storage/        # SQLite 仓储（知识库、会话、记忆、投递看板、简历版本、Run Trace）
├── auth/ & api/    # PBKDF2/JWT/RBAC 认证与 FastAPI SSE 网关
├── evals/ & tests/ # 48 条离线 pytest 回归测试与 Agent / RAG 评测套件
├── docs/           # PRD 文档与演进路线图
└── web/            # React 19 + TypeScript + Vite 前端工作台
```
