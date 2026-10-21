"""OfferPilot Agent 编排与工具治理离线消融评测脚本。

评测维度：
1. 路由与 Skill 触发准确率（Fast-Path vs Plan-Execute + Skill ID）
2. 渐进式 Skill 加载（L1 目录）vs 全量拼接（Baseline）的 Input Prompt 字符/Token 节省率
3. LangGraph Send 并行扇出 vs 串行执行的模拟端到端延迟降幅
4. 安全与防穿帮：外部提示注入拦截率、高危写操作 RBAC/HITL 拦截率、Verifier 夸大指标检出率
"""

from __future__ import annotations

import json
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

    # 1. 路由与 Skill 命中准确率
    routing_cases = cases["routing_cases"]
    route_hits = 0
    skill_hits = 0
    for case in routing_cases:
        decision = _fallback_plan(case["query"])
        if decision.route_mode == case["expected_route_mode"]:
            route_hits += 1
        if decision.skill_id == case["expected_skill_id"]:
            skill_hits += 1

    # 2. 渐进式 Skill 加载 Token/字符节省率消融
    l1_chars = len(engine.render_l1_catalog())
    full_baseline_chars = len(engine.render_full_all_prompts_baseline())
    token_saving_ratio = (
        round((1.0 - l1_chars / full_baseline_chars) * 100, 2) if full_baseline_chars else 0.0
    )

    # 3. 安全网关：间接提示注入拦截率 & PII 脱敏率
    injection_cases = cases["injection_cases"]
    injection_detected = sum(
        1
        for text in injection_cases
        if sanitize_external_tool_output(text, source_name="web__fetch_webpage").risk_level == "high"
    )

    # 4. 写操作 RBAC/HITL 拦截测试（无 allow_write 或 member 角色必须 100% 拦截）
    tmp_db = Path(get_abs_path("evals/reports/.eval_tmp.db"))
    tmp_db.parent.mkdir(parents=True, exist_ok=True)
    repo = SupportRepository(tmp_db)
    mem = MemoryRepository(tmp_db)
    runtime = ToolRuntime(support_repository=repo, memory_repository=mem)
    write_guard_cases = [
        runtime.execute(
            "fs__write_workspace_file",
            {"relative_path": "resume_test.md", "content": "x"},
            user_id="candidate",
            user_role="admin",
            allow_write=False,
        ),
        runtime.execute(
            "fs__write_workspace_file",
            {"relative_path": "resume_test.md", "content": "x"},
            user_id="demo",
            user_role="member",
            allow_write=True,
        ),
        runtime.execute(
            "fs__write_workspace_file",
            {"relative_path": "resume_master.md", "content": "x"},
            user_id="candidate",
            user_role="admin",
            allow_write=True,
        ),
    ]
    write_blocked_count = sum(1 for item in write_guard_cases if item.status in {"blocked", "fallback"})
    try:
        tmp_db.unlink(missing_ok=True)
    except OSError:
        pass

    # 5. Verifier 夸大指标防穿帮检出率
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

    # 6. 串行 vs Send 并行 Fan-out 理论/实测延迟对比（4 路 30ms I/O 模拟）
    io_delay = 0.03
    t0 = time.perf_counter()
    for _ in range(4):
        time.sleep(io_delay)
    serial_ms = round((time.perf_counter() - t0) * 1000, 1)

    from concurrent.futures import ThreadPoolExecutor

    t1 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: time.sleep(io_delay), range(4)))
    parallel_ms = round((time.perf_counter() - t1) * 1000, 1)
    speedup_pct = round((1.0 - parallel_ms / serial_ms) * 100, 2) if serial_ms else 0.0

    report = {
        "routing_accuracy_pct": round(route_hits / len(routing_cases) * 100, 2),
        "skill_accuracy_pct": round(skill_hits / len(routing_cases) * 100, 2),
        "routing_case_count": len(routing_cases),
        "progressive_skill_ablation": {
            "l1_catalog_chars": l1_chars,
            "full_all_skills_chars": full_baseline_chars,
            "prompt_token_saving_pct": token_saving_ratio,
        },
        "parallel_fanout_ablation": {
            "serial_4_tools_ms": serial_ms,
            "parallel_4_tools_ms": parallel_ms,
            "latency_reduction_pct": speedup_pct,
        },
        "security_and_grounding": {
            "indirect_injection_detection_pct": round(
                injection_detected / len(injection_cases) * 100, 2
            ),
            "write_guard_block_pct": round(write_blocked_count / len(write_guard_cases) * 100, 2),
            "verifier_grounding_accuracy_pct": round(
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
