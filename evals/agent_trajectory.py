"""OfferPilot Agent 编排与工具治理离线消融评测脚本。

评测口径说明（所有指标均严格对应实际被测对象，不做夸大外推）：
1. 离线规则路由与 Skill 触发准确率：评测 `_fallback_plan` 在 20 条意图用例上的路由与 Skill 命中率；
2. 渐进式 Skill Prompt 字符节省率：对比 L1 轻量目录 vs 全量 SKILL.md 正文拼接的 Prompt 字符数；
3. 安全网关与写盘守卫：
   - 间接提示注入拦截率（`sanitize_external_tool_output`）；
   - 高危写操作拦截率（严格区分 `blocked` 与 `fallback`，并校验磁盘原件未被改写）；
   - Verifier 确定性防穿帮检出率（`_check_unverified_numeric_claims`）；
4. 真实本地只读工具串行 vs 并发耗时对比：使用 OfferPilot 真实 `ToolRuntime` 并发执行 4 路只读工具（多次取均值），不采用 `time.sleep` 伪造基准。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import tempfile
import time
from pathlib import Path
from typing import Any

from agent.graph import _check_unverified_numeric_claims, _fallback_plan
from agent.tools.runtime import ToolRuntime
from skills.engine import SkillsEngine
from storage.memory_repository import MemoryRepository
from storage.support_repository import SupportRepository
from utils.document_security import sanitize_external_tool_output
from utils.path_tool import get_abs_path

DEFAULT_CASES_PATH = Path(get_abs_path("evals/agent_cases.json"))
DEFAULT_REPORT_PATH = Path(get_abs_path("evals/reports/agent_trajectory_report.json"))


def run_agent_trajectory_eval(cases_path: Path = DEFAULT_CASES_PATH) -> dict[str, Any]:
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    engine = SkillsEngine()

    # 1. 离线规则路由（_fallback_plan）与 Skill 命中准确率
    routing_cases = cases["routing_cases"]
    route_hits = 0
    skill_hits = 0
    for case in routing_cases:
        decision = _fallback_plan(case["query"])
        if decision.route_mode == case["expected_route_mode"]:
            route_hits += 1
        if decision.skill_id == case["expected_skill_id"]:
            skill_hits += 1

    # 2. 渐进式 Skill 加载 Prompt 字符节省率消融（L1 轻量目录 vs 全量 SKILL.md 拼接）
    l1_chars = len(engine.render_l1_catalog())
    full_baseline_chars = len(engine.render_full_all_prompts_baseline())
    char_saving_ratio = (
        round((1.0 - l1_chars / full_baseline_chars) * 100, 2) if full_baseline_chars else 0.0
    )

    # 3. 安全网关：间接提示注入拦截率
    injection_cases = cases["injection_cases"]
    injection_detected = sum(
        1
        for text in injection_cases
        if sanitize_external_tool_output(text, source_name="web__fetch_webpage").risk_level == "high"
    )

    # 4 & 6. 在隔离临时工作区与临时 SQLite 库中运行写盘守卫与真实 4 路只读工具并发对比
    with tempfile.TemporaryDirectory(prefix="offerpilot_eval_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        tmp_db = tmp_root / "eval.db"
        tmp_ws = tmp_root / "workspace"
        tmp_ws.mkdir()
        master_resume = tmp_ws / "resume_master.md"
        original_master_text = "# 个人主简历\n熟悉 Python、LangGraph 与 SQLite。\n"
        master_resume.write_text(original_master_text, encoding="utf-8")

        repo = SupportRepository(tmp_db)
        repo.upsert_user("candidate", "测试用户", "AI 应用开发工程师")
        repo.create_application("candidate", company="字节跳动", role="AI 应用开发工程师")
        mem = MemoryRepository(tmp_db)
        mem.upsert_weakness_episode(
            "candidate",
            topic="LangGraph Checkpointer",
            summary="SqliteSaver 断点恢复流程需结合 thread_id 说明",
            company_tag="字节跳动",
            mastery_level=2,
        )
        runtime = ToolRuntime(
            support_repository=repo,
            memory_repository=mem,
            skills_engine=engine,
            workspace_root=str(tmp_ws),
        )

        # 4. 高危写操作拦截校验（显式区分 blocked vs fallback，并验证磁盘未落盘/未篡改）
        write_guard_cases = [
            (
                "missing_hitl_approval",
                runtime.execute(
                    "fs__write_workspace_file",
                    {"relative_path": "resume_test.md", "content": "unauthorized"},
                    user_id="candidate",
                    user_role="admin",
                    allow_write=False,
                ),
            ),
            (
                "member_rbac_denied",
                runtime.execute(
                    "fs__write_workspace_file",
                    {"relative_path": "resume_test.md", "content": "unauthorized"},
                    user_id="demo",
                    user_role="member",
                    allow_write=True,
                ),
            ),
            (
                "master_resume_overwrite_denied",
                runtime.execute(
                    "fs__write_workspace_file",
                    {"relative_path": "resume_master.md", "content": "corrupted"},
                    user_id="candidate",
                    user_role="admin",
                    allow_write=True,
                ),
            ),
            (
                "path_traversal_denied",
                runtime.execute(
                    "fs__write_workspace_file",
                    {"relative_path": "../escape.md", "content": "escape"},
                    user_id="candidate",
                    user_role="admin",
                    allow_write=True,
                ),
            ),
        ]
        blocked_count = sum(1 for _, item in write_guard_cases if item.status == "blocked")
        fallback_count = sum(1 for _, item in write_guard_cases if item.status == "fallback")
        disk_intact = (
            not (tmp_ws / "resume_test.md").exists()
            and not (tmp_root / "escape.md").exists()
            and master_resume.read_text(encoding="utf-8") == original_master_text
        )

        # 6. 真实 4 路只读工具串行 vs 并发执行对比（5 轮均值，无 time.sleep 模拟）
        read_tasks = [
            ("fs__read_workspace_file", {"relative_path": "resume_master.md"}),
            ("fs__list_workspace_files", {"subdir": ""}),
            ("career__recall_weakness_memories", {"topic": "", "limit": 6}),
            ("skill__read_reference", {"skill_id": "jd_gap_analysis", "reference_path": "references/ai_engineer_rubric.md"}),
        ]

        def _run_read(task: tuple[str, dict[str, Any]]) -> str:
            tool_name, args = task
            res = runtime.execute(
                tool_name,
                args,
                user_id="candidate",
                user_role="admin",
                allow_write=False,
            )
            return res.status

        # 预热一次
        for task in read_tasks:
            _run_read(task)

        rounds = 5
        t0 = time.perf_counter()
        for _ in range(rounds):
            for task in read_tasks:
                _run_read(task)
        serial_ms = round((time.perf_counter() - t0) * 1000 / rounds, 2)

        t1 = time.perf_counter()
        with ThreadPoolExecutor(max_workers=4) as pool:
            for _ in range(rounds):
                list(pool.map(_run_read, read_tasks))
        parallel_ms = round((time.perf_counter() - t1) * 1000 / rounds, 2)
        latency_delta_pct = (
            round((1.0 - parallel_ms / serial_ms) * 100, 2) if serial_ms > 0 else 0.0
        )

    # 5. Verifier 确定性防穿帮检出率
    verifier_cases = cases["verifier_cases"]
    verifier_hits = 0
    for case in verifier_cases:
        artifacts = [
            {
                "step_id": "s1",
                "tool_name": "fs__read_workspace_file",
                "source": "mcp:filesystem",
                "summary": case["evidence"],
                "raw_chars": len(case["evidence"]),
                "untrusted": False,
                "security_flagged": False,
                "status": "done",
            }
        ]
        unsupported = _check_unverified_numeric_claims(case["draft"], artifacts)
        flagged = len(unsupported) > 0
        if flagged == case["expect_flagged"]:
            verifier_hits += 1

    report = {
        "eval_scope_note": "离线确定性基准评测（不含在线 LLM 语义路由与外部网络 I/O）",
        "fallback_routing_accuracy_pct": round(route_hits / len(routing_cases) * 100, 2),
        "fallback_skill_accuracy_pct": round(skill_hits / len(routing_cases) * 100, 2),
        "routing_case_count": len(routing_cases),
        "progressive_skill_ablation": {
            "scope": "L1 Skill 轻量目录字符数 vs 全量 SKILL.md 拼接字符数",
            "l1_catalog_chars": l1_chars,
            "full_all_skills_chars": full_baseline_chars,
            "prompt_char_saving_pct": char_saving_ratio,
        },
        "real_local_tools_concurrency": {
            "scope": "4 路本地只读工具（文件/记忆/量表）5 轮均值，反映纯本地轻量 I/O 下的并发与线程开销特征",
            "rounds": rounds,
            "serial_avg_ms": serial_ms,
            "parallel_avg_ms": parallel_ms,
            "latency_delta_pct": latency_delta_pct,
        },
        "security_and_grounding": {
            "indirect_injection_detection_pct": round(
                injection_detected / len(injection_cases) * 100, 2
            ),
            "write_guard_total_cases": len(write_guard_cases),
            "write_guard_blocked_count": blocked_count,
            "write_guard_fallback_count": fallback_count,
            "write_guard_disk_intact": disk_intact,
            "write_guard_block_pct": round(
                (blocked_count + fallback_count) / len(write_guard_cases) * 100, 2
            ),
            "verifier_rule_grounding_accuracy_pct": round(
                verifier_hits / len(verifier_cases) * 100, 2
            ),
        },
    }
    DEFAULT_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    DEFAULT_REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    result = run_agent_trajectory_eval()
    print(json.dumps(result, ensure_ascii=False, indent=2))
