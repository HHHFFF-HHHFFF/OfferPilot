# OfferPilot

**多智能体求职辅助工作台** —— 覆盖 **JD 诊断、简历优化与面试复盘** 的全栈个人求职 Agent 平台。

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-StateGraph%20%7C%20HITL-1C3C3C)
![MCP](https://img.shields.io/badge/MCP-Host%20%26%20Server-0F766E)
![FastAPI](https://img.shields.io/badge/FastAPI-SSE%20%7C%20JWT%2FRBAC-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19%20%7C%20TypeScript-61DAFB?logo=react&logoColor=black)
![Tests](https://img.shields.io/badge/pytest-40%20passed-16A34A)

---

## 能做什么

| 核心场景 | 解决的问题 | 系统能力 |
| --- | --- | --- |
| **JD 深度诊断** | 岗位要求多、对照简历效率低 | 并行拉取 JD、主简历、个人笔记与历史盲区，输出岗位匹配度与备考缺口清单 |
| **有据可查的简历优化** | AI 润色容易编造指标、覆盖原件风险高 | 对照工作区真实项目资料生成逐段 Diff，经 Verifier 核验与**人工审批**后再另存新版 |
| **面试复盘与复训** | 面试失分点聊完就忘、反复踩坑 | 自动脱敏并拆解失分根因，写入带**遗忘曲线**（1/3/7/14/30 天）的薄弱点记忆库 |
| **投递与知识管理** | 面经笔记零散、投递进度难追踪 | 内置混合 RAG 个人资料库运营、投递看板，以及可跨 IDE 复用的自研 MCP Server |

---

## 核心编排流程

项目不依赖高层黑盒封装，直接使用 **LangGraph `StateGraph` 原语**构建可控状态机：

```mermaid
flowchart TD
    IN(["用户输入"]) --> PLAN["Planner 路由 (L1 Skill 目录)"]
    PLAN -->|简单问答| FAST["Fast-Path 单步执行"] --> OUT(["SSE 输出与记忆沉淀"])
    PLAN -->|复杂任务| SKILL["按需加载 Skill (L2 SOP + 工具白名单)"]
    SKILL -->|Send 并行扇出| TOOLS["多路 MCP 工具并发拉数 (安全扫描 + 压缩)"]
    TOOLS -->|Reducer 汇聚| SUB["Critic-Refiner 独立子图 (评审 + 生成 Diff)"]
    SUB --> VERIFY["Verifier 证据核验"]
    VERIFY -->|未通过且未达重试上限| SUB
    VERIFY -->|仅只读| OUT
    VERIFY -->|含写操作| GATE["HITL 审批门 (interrupt 挂起 + SqliteSaver)"]
    GATE -->|人工批准| COMMIT["受控写入新版简历"] --> OUT
    GATE -->|取消写入| OUT
```

---

## 架构设计摘要

| 层次 | 关键实现 | 代码位置 |
| --- | --- | --- |
| **编排内核** | 显式 `StateGraph`、Fast-Path / Plan-Execute 双路径、`Send` 并发扇出、独立 `Subgraph` 隔离、`SqliteSaver` 断点持久化与原生 `interrupt()` 审批 | [agent/graph.py](agent/graph.py) · [agent/orchestrator.py](agent/orchestrator.py) |
| **工具治理** | 统一 `ToolRegistry`、RBAC ∩ Skill 动态 `bind_tools` 裁剪、可信 `user_id` 强绑定、超时降级、Tool Output Compaction、间接提示注入扫描与 PII 脱敏 | [agent/tools/runtime.py](agent/tools/runtime.py) · [utils/document_security.py](utils/document_security.py) |
| **双向 MCP** | 标准 MCP Host（支持 `stdio` / `Streamable HTTP`）+ 自研 `career-context-mcp` Server、受限工作区 `filesystem` Server、防 SSRF 的 `fetch` Server | [mcp_hub/](mcp_hub/) · [config/mcp_servers.yml](config/mcp_servers.yml) |
| **渐进式 Skills** | 扫描 `skills/*/SKILL.md` Frontmatter：L1 仅注入轻量目录省 Token，L2 按需加载 SOP 与工具白名单，L3 按需读取 `references/` 量表 | [skills/engine.py](skills/engine.py) |
| **RAG 与记忆** | Chroma 向量 + SQLite FTS5 BM25 + RRF + `qwen3-rerank` + Chunk 级 SHA-256 幂等入库；工作记忆、滚动摘要、求职画像与遗忘曲线薄弱点记忆 | [rag/](rag/) · [memory/](memory/) · [storage/](storage/) |
| **全栈交付** | FastAPI + JWT/RBAC + SSE 流式推送（含 Plan 进度与 Diff 审批恢复接口）+ React 19 工作台 | [api/app.py](api/app.py) · [web/](web/) |

---

## 实测指标

项目包含 **40 条离线 `pytest`**（全链路覆盖，无需外部 API Key 即可运行）与离线消融评测脚本（[evals/agent_trajectory.py](evals/agent_trajectory.py)）：

| 评测维度 | 离线实测结果 |
| --- | --- |
| 离线单元测试通过率 | **40 / 40 (100%)** |
| 路由模式 & L1 Skill 命中率（20 用例） | **100.0%** |
| 渐进式 Skill 加载 Prompt 字符节省率（352 vs 2,020 字符） | **82.57%** |
| 4 路并发 Fan-out vs 串行执行延迟降幅 | **64.97%** |
| 间接提示注入拦截 / 未审批写操作拦截 / Verifier 防穿帮检出 | **100.0%** |

---

## 快速开始

### 1. 安装依赖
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

# 可选：接入通义千问在线模型与混合向量精排（未配置时自动以离线降级模式体验完整编排与审批流）
$env:DASHSCOPE_API_KEY = "your_api_key"
```

### 3. 启动服务

```powershell
# 一键启动后端 (8000) + 前端 (5173)
.\scripts\start_dev.ps1
```

也可以分别手动启动：

```powershell
# 后端 API
python -m uvicorn api.main:app --reload --host 127.0.0.1 --port 8000

# 前端工作台
cd web
pnpm install
pnpm dev
```

### 默认账户与个人资料替换

| 账户 ID | 角色 | 权限说明 |
| --- | --- | --- |
| `candidate` | `admin` | 完整权限：对话编排、HITL 简历写盘审批、知识库运营、记忆与投递看板 |
| `demo` | `member` | 只读演示：可对话体验，后端 RBAC 自动拦截知识库管理与磁盘写入 |

- 替换个人简历：直接编辑 [data/workspace/resume_master.md](data/workspace/resume_master.md)（受安全策略保护，审批落盘会另存为新版本文件，不会覆盖原件）。
- 导入个人笔记与面经：将 `.md` / `.txt` / `.pdf` 放入 `data/knowledge_base/` 或在前端「个人资料库运营」页面上传同步。

---

## 测试与评测命令

```powershell
# 运行全部 40 条离线单元测试
python -m pytest -v

# 运行 Agent 编排与工具治理消融评测
python -m evals.agent_trajectory

# 同步向量库并运行混合 RAG 检索评测（需配置 DASHSCOPE_API_KEY）
python -m rag.vector_store
python -m evals.rag_retrieval
```

---

## 跨 IDE 复用自研 MCP Server

`career-context-mcp` 遵循标准 MCP `stdio` 协议，可直接接入 **Cursor** 或 **Claude Desktop**，复用同一套知识库、薄弱点记忆与投递看板：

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

- **Tools**：`search_knowledge`、`recall_weakness_memories`、`list_applications`
- **Resources**：`career://profile/{user_id}`、`career://weaknesses/{user_id}`

---

## 目录概览

```text
├── agent/          # LangGraph StateGraph 编排图、Critic-Refiner 子图、ToolRuntime 治理层
├── mcp_hub/        # MCP Host 管理器 + career / filesystem / fetch 三个标准 MCP Server
├── skills/         # 渐进式 Skills 引擎与 jd_gap_analysis / code_grounded_resume / interview_postmortem
├── rag/            # 混合检索（Chroma + FTS5 + RRF + Rerank）与 Chunk 级幂等入库
├── memory/         # 增量滚动摘要、低敏求职画像与薄弱点提取
├── storage/        # SQLite 仓储（知识库、会话、记忆、投递看板、简历版本、Run Trace）
├── auth/ & api/    # PBKDF2/JWT/RBAC 认证与 FastAPI SSE 网关
├── evals/ & tests/ # 40 条离线 pytest 与 Agent / RAG 评测套件
├── docs/           # PRD 文档与演进路线图
└── web/            # React 19 + TypeScript 工作台
```
