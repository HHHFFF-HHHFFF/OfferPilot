"""统一加载 OfferPilot 各 LangGraph 节点提示词模板。"""

from __future__ import annotations

from utils.config_handler import prompts_config
from utils.logger_handler import logger
from utils.path_tool import get_abs_path


def _load_prompt(config_key: str, prompt_name: str) -> str:
    try:
        prompt_path = get_abs_path(prompts_config[config_key])
    except KeyError as error:
        logger.error("[prompt loader] 缺少配置项 %s", config_key)
        raise error

    try:
        with open(prompt_path, "r", encoding="utf-8") as prompt_file:
            return prompt_file.read()
    except Exception as error:
        logger.error("[prompt loader] 解析%s提示词失败：%s", prompt_name, error)
        raise


def load_rag_prompts() -> str:
    return _load_prompt("rag_summarize_prompt_path", "RAG 检索总结")


def load_planner_prompts() -> str:
    return _load_prompt("planner_prompt_path", "规划路由节点")


def load_executor_prompts() -> str:
    return _load_prompt("executor_prompt_path", "快速执行节点")


def load_critic_prompts() -> str:
    return _load_prompt("critic_prompt_path", "评审 Critic 子图节点")


def load_refiner_prompts() -> str:
    return _load_prompt("refiner_prompt_path", "重构 Refiner 子图节点")


def load_verifier_prompts() -> str:
    return _load_prompt("verifier_prompt_path", "证据核验 Verifier 节点")
