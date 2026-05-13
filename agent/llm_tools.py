"""
LLM 工具集

提供 Agent 可调用的工具函数：
- 针对性代码修复（基于评测报告中的错误特征）
- 知识点讲解生成
- 反馈话术生成
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import requests

from .config import AgentConfig, ModelConfig
from .report import DiffItem, ErrorType, EvaluationReport


def _call_llm(
    prompt: str,
    system: str = "",
    config: ModelConfig | None = None,
) -> str | None:
    """调用 LLM API"""
    if config is None:
        config = ModelConfig.from_env()

    if not config.api_key:
        raise ValueError("API key 未配置")

    messages: list[dict[str, str]] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    headers = {
        "Authorization": f"Bearer {config.api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": config.model_name,
        "messages": messages,
        "temperature": config.temperature,
        "max_tokens": config.max_tokens,
    }

    try:
        resp = requests.post(
            config.api_endpoint, json=payload,
            headers=headers, timeout=config.timeout,
        )
        if resp.status_code != 200:
            return None

        data = resp.json()
        choices = data.get("choices", [])
        if not choices:
            return None

        content = (choices[0].get("message", {}).get("content") or "").strip()
        if content.startswith("```"):
            content = re.sub(r"^```[a-zA-Z0-9_-]*\n", "", content)
            content = re.sub(r"\n```$", "", content).strip()
        return content

    except Exception:
        return None


def _load_language_docs(docs_dir: Path, limit: int = 4, keywords: list[str] | None = None) -> str:
    """加载相关语法文档片段"""
    if not docs_dir.exists():
        return ""

    docs: list[tuple[int, str]] = []
    search_tokens = set(keywords or [])

    for md in sorted(docs_dir.rglob("*.md")):
        try:
            content = md.read_text(encoding="utf-8")
        except Exception:
            continue
        score = sum(1 for t in search_tokens if t.lower() in content.lower()) if search_tokens else 1
        if score > 0:
            docs.append((score, f"[{md.name}]\n{content[:2000]}"))

    docs.sort(key=lambda x: x[0], reverse=True)
    return "\n\n".join(text for _, text in docs[:limit])


# ─── Agent 工具函数 ───

def tool_fix_code(
    file_path: Path,
    error_features: list[dict[str, str]],
    config: AgentConfig | None = None,
) -> str | None:
    """
    工具：针对性修复代码

    根据评测报告中的错误特征，调用 LLM 修复指定文件。
    返回修复后的完整代码，或 None 表示修复失败。
    """
    if config is None:
        config = AgentConfig()

    current_code = file_path.read_text(encoding="utf-8")

    error_desc = "\n".join(
        f"- [{e['type']}] {e['description']}" + (f" (建议: {e['suggestion']})" if e.get('suggestion') else "")
        for e in error_features
    )

    keywords = []
    for e in error_features:
        keywords.extend(re.findall(r"[a-zA-Z_]\w{2,}", e.get("description", "")))

    docs_text = _load_language_docs(config.language_docs_dir, keywords=keywords)

    prompt = (
        "你是 GoboScript 代码修复专家。请根据以下错误信息修复代码。\n"
        "只输出修复后的完整代码，不要解释。\n\n"
        f"文件: {file_path.name}\n\n"
        f"错误列表:\n{error_desc}\n\n"
        f"当前代码:\n{current_code}\n\n"
    )
    if docs_text:
        prompt += f"语法参考:\n{docs_text}\n"

    return _call_llm(
        prompt,
        system="你是 GoboScript 语法修复器。仅返回修复后的完整代码。",
        config=config.model,
    )


def tool_generate_feedback(
    report: EvaluationReport,
    config: AgentConfig | None = None,
) -> str:
    """
    工具：生成教学反馈

    根据评测报告生成面向学生的友好反馈，指出问题并给出引导。
    """
    if config is None:
        config = AgentConfig()

    error_summary = "\n".join(
        f"- {d.description}" for d in report.diffs
        if d.severity.value in ("error", "critical")
    )

    prompt = (
        "你是一位友善的 Scratch 编程教练。\n"
        "学生提交了一段积木代码，评测结果如下。\n"
        "请用简洁、鼓励的语气告诉学生哪里需要改进，不要直接给出答案。\n\n"
        f"项目: {report.project_name}\n"
        f"得分: {report.score:.0%}\n"
        f"问题列表:\n{error_summary}\n"
    )

    result = _call_llm(prompt, config=config.model)
    return result or "你的代码还有一些小问题，再检查一下逻辑试试看！"


def tool_generate_encouragement(
    project_name: str,
    config: AgentConfig | None = None,
) -> str:
    """
    工具：生成通关鼓励

    学生代码通过评测后，生成鼓励话术。
    """
    if config is None:
        config = AgentConfig()

    prompt = (
        f"学生成功完成了 Scratch 编程项目 '{project_name}'。\n"
        "请用一两句话鼓励他们，语气活泼友好。"
    )

    result = _call_llm(prompt, config=config.model)
    return result or f"太棒了！你成功完成了 {project_name} 项目！"


def tool_explain_concept(
    concept: str,
    context: str = "",
    config: AgentConfig | None = None,
) -> str:
    """
    工具：知识点讲解

    当学生对某概念反复出错时，Agent 调用此工具进行辅助讲解。
    """
    if config is None:
        config = AgentConfig()

    docs_text = _load_language_docs(config.language_docs_dir, keywords=[concept])

    prompt = (
        f"请用简单易懂的方式讲解编程概念: {concept}\n"
        "面向初学 Scratch 编程的学生，用中文回答。\n"
    )
    if context:
        prompt += f"学生遇到的问题背景: {context}\n"
    if docs_text:
        prompt += f"\n参考资料:\n{docs_text}\n"

    result = _call_llm(prompt, config=config.model)
    return result or f"关于 {concept}，这是编程中的一个重要概念..."


def apply_fix_to_file(file_path: Path, new_code: str) -> bool:
    """将修复后的代码写入文件"""
    if not new_code or len(new_code.strip()) < 10:
        return False

    old_code = file_path.read_text(encoding="utf-8")
    if new_code.strip() == old_code.strip():
        return False

    file_path.write_text(new_code.rstrip() + "\n", encoding="utf-8")
    return True
