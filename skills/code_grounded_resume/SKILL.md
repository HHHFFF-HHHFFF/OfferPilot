---
skill_id: code_grounded_resume
name: 简历定向优化
description: 结合本地真实项目与资料改写简历内容，生成修改对比（Diff），经你确认后再另存为新版本。
allowed_tools:
  - fs__list_workspace_files
  - fs__read_workspace_file
  - fs__write_workspace_file
  - career__search_knowledge
  - career__recall_weakness_memories
  - career__list_applications
  - skill__read_reference
required_mcp:
  - filesystem
  - career_context
risk_level: write
references:
  - references/star_checklist.md
---

# 代码级防穿帮简历改写 SOP

## 目标
基于工作区内的真实项目源码、架构文档与评测报告，对简历项目经历进行 STAR 量化重构；所有改写必须通过 Verifier 证据核验，写入磁盘前必须触发 LangGraph HITL 人工审批。

## 执行步骤
1. 读取现有主简历（`resume_master.md`）与工作区相关源码/文档摘要，核实每一项技术栈与量化指标的真实出处。
2. 按需加载 `references/star_checklist.md` 作为改写检查清单。
3. 在独立的 Critic-Refiner 子图中完成：
   - **Critic 评审**：标出原简历中空洞、缺乏指标或面试一追问就容易穿帮的表述；
   - **Refiner 重构**：输出“修改前 vs 修改后”的逐段 Diff，并为每条亮点配套 2~3 道代码级面试深挖问题与答题要点。
4. 提交至 Verifier 节点核验：若存在无法在源码/知识库佐证的量化宣称，必须打回修正并降级为定性事实描述。
5. 需要保存新版简历文件时，严禁直接覆盖 `resume_master.md`；必须生成新文件名（如 `resume_<target>_v1.md`）并交由 `approval_gate_node` 触发人工 Diff 审批后方可写入。

## 工具边界
- `fs__write_workspace_file` 仅可在用户通过 HITL 审批后由 `commit_action_node` 调用。
- 严禁编造未经实测的百分比、QPS 或延迟数据。
