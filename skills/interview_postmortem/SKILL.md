---
skill_id: interview_postmortem
name: 面试复盘沉淀与薄弱点追踪
description: 当用户粘贴面试复盘笔记、问答记录或总结答错/卡壳的知识点，希望结构化归因并沉淀到遗忘曲线薄弱点记忆时触发。
allowed_tools:
  - career__search_knowledge
  - career__recall_weakness_memories
  - career__list_applications
  - skill__read_reference
required_mcp:
  - career_context
risk_level: read
references:
  - references/postmortem_schema.md
---

# 面试复盘沉淀与薄弱点追踪 SOP

## 目标
将零散的面试复盘文本转化为结构化归因报告、参考补强答案与可追踪的遗忘曲线薄弱点记忆。

## 执行步骤
1. 读取用户复盘文本，先识别涉及公司、面试轮次、答对亮点与失分问题（自动忽略并脱敏手机号/邮箱/薪资等 PII）。
2. 联动 `career__search_knowledge` 检索个人知识库中与失分问题对应的技术笔记；联动 `career__recall_weakness_memories` 检查是否为重复暴露的旧盲区。
3. 按需加载 `references/postmortem_schema.md`，按四类失分根因归类：原理深度不足、工程边界缺失、表达缺乏结构、项目细节断层。
4. 输出结构化复盘报告：
   - **本场表现速览**（亮点 + 失分项）；
   - **失分题逐题复盘**（原题 | 失分根因 | 面试官期望听到的高分要点 | 知识库参考出处）；
   - **待沉淀薄弱点清单**（主题 | 建议掌握度 1-5 | 计划复训重点），由 `post_memory_node` 自动落库并计算下次复习时间。

## 工具边界
- 不修改本地代码文件；记忆落库前必须执行 PII 脱敏。
