# MCP 协议与 Progressive Skills 工程实践笔记

## 1. Model Context Protocol (MCP) 核心价值
- MCP 统一了 Agent Host/Client 与外部工具/数据源（MCP Server）之间的 JSON-RPC 2.0 通信协议，解决多框架下工具重复胶水适配的 `M×N` 复杂度问题。
- 常见传输方式：本地进程使用 `stdio`（低延迟、适合本地文件系统与 SQLite），跨网络微服务使用 `Streamable HTTP`（替代早期独立 SSE 端点）。
- 生产级 MCP Host 治理要点：命名空间隔离（`server__tool` 防重名）、连接超时与熔断降级、按角色/Skill 裁剪可见工具集、以及对外部返回内容执行间接提示注入扫描。

## 2. 双向 MCP 架构
- 对外作为 MCP Host 消费标准工具生态（filesystem / fetch / sqlite / github）；
- 对内将自研的核心能力（混合 RAG 知识库、分层记忆系统）封装为标准 MCP Server（暴露 Tools 与 Resources），实现 Web Agent 与 IDE（Cursor / Claude Desktop）跨端共享上下文。

## 3. Progressive Disclosure Skills（渐进式披露技能引擎）
- 当 Agent 拥有数十个 SOP 与工具时，全量拼接 System Prompt 会导致高昂的 Input Token 成本和注意力稀释（Context Rot）。
- 渐进式披露分三层：
  - L1：常驻 System Prompt 仅暴露轻量目录（`skill_id` + 一句话触发条件）；
  - L2：命中意图后按需加载完整 `SKILL.md` SOP，并联动动态 `bind_tools` 裁剪为最小权限工具白名单；
  - L3：执行到校验或格式化步骤时按需读取 `references/` 中的评分量表与模板。
