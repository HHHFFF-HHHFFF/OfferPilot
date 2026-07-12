# 数据目录说明

- `knowledge_base/`：个人求职知识库目录（支持 `.md`、`.txt`、`.pdf`），默认内置 3 份 AI 应用工程师面试与架构示例笔记，可随时替换为你的个人八股、面经与项目文档。
- `workspace/`：受限工作区目录（`filesystem` MCP Server 唯一允许写入的根目录），包含主简历模板 `resume_master.md`（受安全策略保护禁止直接覆盖，经 HITL 审批后另存为新版本简历）。
- `seed_users.json`：非敏感默认账户（`candidate` / `demo`）与示例投递记录，仅在数据库首次初始化为空时导入。
- 本地运行产物 `offerpilot.db`、`checkpoints.db`、`uploads/` 已由 `.gitignore` 忽略，不提交到 Git。
