#!/usr/bin/env python3
"""
从微调模型提取生成的gs文件内容，并写入到对应的gs工程下的gs文件中。
改进版：支持 Qwen 推理模式的 reasoning_content 提取
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

import requests

# ==================== 配置项 ====================
# 微调模型API配置 - 需要用户填入
MODEL_API_KEY = os.getenv("MODEL_API_KEY", "")  # ikuncode API密钥
MODEL_NAME = "gemini-3.1-pro-preview"  # 使用的模型名称
MODEL_API_ENDPOINT = "https://api.ikuncode.cc/v1/chat/completions"  # ikuncode OpenAI兼容端点
FALLBACK_MODELS = [
    "Qwen/Qwen3.5-35B-A3B",
    "Qwen/Qwen3.5-122B-A10B",
]  # 主模型失败时的后备模型
# ================================================

# GS代码识别关键字
GS_KEYWORDS = {
    "event": ["when", "broadcast", "receive", "onflag", "onclicked", "onkey"],
    "control": ["repeat", "forever", "if", "else", "wait", "stop", "until"],
    "motion": ["move", "turn", "go", "glide", "set", "change", "goto", "change_y"],
    "sensing": ["touching", "distance", "key", "mouse"],
    "variables": ["set", "change", "show", "hide", "ask", "var"],
}

GS_KEYWORD_LIST = [
    kw
    for keywords in GS_KEYWORDS.values()
    for kw in keywords
]


def extract_json_from_reasoning(reasoning_text: str) -> dict | None:
    """从推理文本中提取 JSON 代码（用于处理 Qwen 推理模式）。"""
    # 方法1: 查找最后一个 JSON 对象
    json_pattern = r'\{[\s\S]*\}'
    matches = re.findall(json_pattern, reasoning_text)
    if matches:
        for match in reversed(matches):  # 从后往前查找
            try:
                data = json.loads(match)
                if isinstance(data, dict):
                    return data
            except json.JSONDecodeError:
                continue
    
    # 方法2: 查找 markdown code blocks 中的 JSON
    if '```json' in reasoning_text:
        start = reasoning_text.find('```json') + 7
        end = reasoning_text.find('```', start)
        if end > start:
            try:
                return json.loads(reasoning_text[start:end].strip())
            except:
                pass
    
    if '```' in reasoning_text:
        start = reasoning_text.find('```') + 3
        end = reasoning_text.find('```', start)
        if end > start:
            try:
                return json.loads(reasoning_text[start:end].strip())
            except:
                pass
    
    return None


def get_expected_gs_files(project_dir: Path) -> list[str]:
    """从 goboscript.toml 提取项目期望的 .gs 文件列表。"""
    toml_path = project_dir / "goboscript.toml"
    if not toml_path.exists():
        return []

    try:
        content = toml_path.read_text(encoding="utf-8")
    except Exception:
        return []

    matches = re.findall(r'=\s*"([^"\n]+\.gs)"', content)
    files: list[str] = []
    for filename in matches:
        if filename not in files:
            files.append(filename)

    if files:
        return files

    # 兼容简化配置：若toml不包含文件映射，则回退使用目录现有 .gs 文件名
    for gs_path in sorted(project_dir.glob("*.gs")):
        if gs_path.name not in files:
            files.append(gs_path.name)

    return files


def scan_project_assets(project_dir: Path, max_assets: int = 80) -> list[str]:
    """扫描项目 assets 目录中的资源文件。"""
    assets_dir = project_dir / "assets"
    if not assets_dir.exists() or not assets_dir.is_dir():
        return []

    assets: list[str] = []
    for path in sorted(assets_dir.rglob("*")):
        if path.is_file():
            try:
                rel_path = path.relative_to(project_dir).as_posix()
            except ValueError:
                rel_path = path.name
            assets.append(rel_path)
            if len(assets) >= max_assets:
                break
    return assets


def summarize_existing_gs_files(
    project_dir: Path, expected_files: list[str], max_lines_per_file: int = 8
) -> dict[str, str]:
    """提取现有GS文件结构摘要，用于提示词上下文。"""
    summaries: dict[str, str] = {}
    for filename in expected_files:
        file_path = project_dir / filename
        if not file_path.exists() or not file_path.is_file():
            continue

        try:
            text = file_path.read_text(encoding="utf-8")
        except Exception:
            continue

        if is_reasoning_contaminated_text(text):
            continue

        lines = [line.rstrip() for line in text.splitlines()]
        non_empty_lines = [line for line in lines if line.strip()]
        preview_lines = non_empty_lines[:max_lines_per_file]

        keywords_found = [kw for kw in GS_KEYWORD_LIST if kw in text.lower()]
        keywords_preview = ", ".join(sorted(set(keywords_found))[:8])
        preview_block = "\\n".join(preview_lines)

        summaries[filename] = (
            f"lines={len(lines)}, non_empty={len(non_empty_lines)}, keywords=[{keywords_preview}]\\n"
            f"preview:\\n{preview_block}"
        ).strip()

    return summaries


def build_project_prompt(
    project_name: str,
    expected_files: list[str],
    asset_files: list[str],
    existing_gs_summaries: dict[str, str],
) -> str:
    """根据项目文件和资源扫描结果构建增强提示词。"""
    expected_files_text = "\n".join(f"- {name}" for name in expected_files) if expected_files else "- stage.gs"

    costumes = [
        name for name in asset_files
        if name.lower().endswith((".svg", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"))
    ]
    sounds = [
        name for name in asset_files
        if name.lower().endswith((".wav", ".mp3", ".ogg", ".m4a"))
    ]

    costumes_text = ", ".join(costumes[:60]) if costumes else "(none)"
    sounds_text = ", ".join(sounds[:60]) if sounds else "(none)"

    summary_blocks: list[str] = []
    for filename in expected_files:
        summary = existing_gs_summaries.get(filename)
        if summary:
            summary_blocks.append(f"[{filename}]\\n{summary}")
    existing_summary_text = "\n\n".join(summary_blocks) if summary_blocks else "(no existing GS summary available)"

    relevant_docs = (
        "GoboScript syntax quick reference (strict):\\n"
        "- Whitespace and indentation have no semantic meaning; statements end with semicolons ';'.\\n"
        "- Comments: only single-line comments using '#', do NOT use '//' or '/* */'.\\n"
        "- Numbers: decimal / hex / oct / bin are allowed (e.g. 1024, 0xFF, 0o777, 0b111).\\n"
        "- Strings: use double quotes, escapes like \\n, \\t, \\\" are valid.\\n"
        "- Booleans: true/false are valid (compiled as 1/0).\\n"
        "- Boolean coercion: non-boolean expressions in if/until conditions are auto-coerced; e.g. if timer() { ... }.\\n"
        "- Declare variables with initialization: var x = 0;\\n"
        "- Common statements: set_x, set_y, set_size, goto, change_x, change_y, wait;\\n"
        "- Events/blocks: onflag { ... }, onkey \"left arrow\" { ... }, if { ... }, until { ... }, repeat { ... };\\n"
        "- Condition examples (use these styles): key_pressed(\"right arrow\"), touching_color(\"#ff0000\"), touching_mouse_pointer();\\n"
        "- Do NOT use invalid forms: touching \"Bowl\", touching(Bowl), if key \"right arrow\".\\n"
        "- Collision rule for this project: use touching_color(\"#ff0000\") (or touching_mouse_pointer()) instead of touching sprite name.\\n"
        "- Sound call examples: start_sound(\"name\") or play_sound_until_done(\"name\"); do NOT use play_sound.\\n"
        "- Asset usage examples: costumes \"assets/xxx.svg\" as \"name\"; sounds \"assets/xxx.wav\" as \"name\"; use only listed assets."
    )

    output_format_blocks = "\n".join(f"---{name}---\n(代码内容)" for name in expected_files) if expected_files else "---stage.gs---\n(代码内容)"

    return (
        "你是一个基于 goboscript 的 Scratch 编程教练。\\n"
        "你的任务是将用户的需求转化为可编译的 goboscript 代码。\\n\\n"
        f"【项目信息】\\n"
        f"- 项目名: {project_name}\\n"
        f"- 目标 gs 文件清单（必须完整覆盖，不可新增，不可遗漏）:\\n{expected_files_text}\\n\\n"
        "【当前环境可用素材】\\n"
        f"- 造型(costumes): {costumes_text}\\n"
        f"- 声音(sounds): {sounds_text}\\n\\n"
        "【语法参考手册】\\n"
        f"{relevant_docs}\\n\\n"
        "【当前工程摘要（用于风格对齐）】\\n"
        f"{existing_summary_text}\\n\\n"
        "【编写规范】\\n"
        "1. 仅生成目标 gs 文件清单中的文件；\\n"
        "2. 变量必须初始化，如: var x = 0;\\n"
        "3. 只能使用素材列表中存在的文件名；\\n"
        "4. 注释只能使用 # 单行注释；\\n"
        "5. 所有语句末尾必须带分号 ;\\n"
        "6. 必须输出可编译、完整的 goboscript 代码；\\n"
        "7. 禁止输出解释、分析、思考过程、markdown 代码围栏。\\n\\n"
        "【用户需求】\\n"
        f"请为项目 {project_name} 生成完整且可编译的游戏逻辑。\\n\\n"
        "请仅输出代码块，格式如下：\\n"
        f"{output_format_blocks}"
    )


def extract_gs_files_from_blocks(
    raw_text: str, expected_files: list[str], debug: bool = False
) -> dict[str, str]:
    """从 ---filename--- 分段格式中提取 gs 文件内容。"""
    if not raw_text:
        return {}

    pattern = r'---\s*([^\n\r-]+?\.gs)\s*---\s*\n([\s\S]*?)(?=\n---\s*[^\n\r-]+?\.gs\s*---|\Z)'
    matches = re.findall(pattern, raw_text, flags=re.IGNORECASE)
    if not matches:
        return {}

    parsed: dict[str, str] = {}
    expected_lower = {name.lower(): name for name in expected_files}
    for filename, body in matches:
        name = filename.strip()
        if name.lower() in expected_lower:
            name = expected_lower[name.lower()]

        code = normalize_extracted_code(body)
        if len(code) >= 10 and looks_like_gs_program(code):
            parsed[name] = code

    if debug:
        print(f"  [DEBUG] 分段格式提取命中 {len(parsed)} 个文件")

    return parsed


def normalize_extracted_code(code: str) -> str:
    """清理从推理文本中提取的代码段。"""
    cleaned = code.strip()
    cleaned = cleaned.strip('"')
    cleaned = cleaned.strip("'")

    if "\\n" in cleaned and "\n" not in cleaned:
        cleaned = cleaned.replace("\\n", "\n")
    if "\\t" in cleaned:
        cleaned = cleaned.replace("\\t", "\t")

    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)

    return cleaned.strip()


def is_reasoning_contaminated_text(text: str) -> bool:
    """判断文本是否是推理/解释内容而非纯GS代码。"""
    lower = text.lower()
    markers = [
        "thinking process",
        "inference:",
        "logic:",
        "keywords:",
        "snippet:",
        "i will",
        "analysis",
        "**",
    ]
    hit_count = sum(1 for marker in markers if marker in lower)
    return hit_count >= 2


def looks_like_gs_program(text: str) -> bool:
    """检查文本是否像可执行GS程序，而不是说明性文字。"""
    if not text or len(text.strip()) < 10:
        return False

    if is_reasoning_contaminated_text(text):
        return False

    lower = text.lower().strip()
    first_lines = [line.strip().lower() for line in text.splitlines()[:6] if line.strip()]
    starters = (
        "set_",
        "var ",
        "on",
        "costumes",
        "sounds",
        "hide",
        "show",
        "goto",
        "change_",
    )
    if first_lines and not any(line.startswith(starters) for line in first_lines):
        if "onflag" not in lower and "var " not in lower and "set_" not in lower:
            return False

    return True


def is_reasonable_gs_candidate(
    gs_files: dict[str, str], expected_files: list[str] | None = None
) -> bool:
    """检查候选结果是否存在明显低质量模式。"""
    if not gs_files:
        return False

    normalized_values = [value.strip() for value in gs_files.values() if isinstance(value, str)]
    if len(normalized_values) >= 2 and len(set(normalized_values)) == 1:
        return False

    for filename, code in gs_files.items():
        lower_name = filename.lower().strip()
        lower_code = code.lower().strip()

        if lower_name != "stage.gs":
            sprite_signals = ["onflag", "onkey", "onclick", "set_x", "set_y", "costumes", "goto", "move", "change_"]
            if not any(signal in lower_code for signal in sprite_signals):
                return False

            if lower_code.startswith("var ") and "\n" not in code and len(lower_code) < 80:
                return False

    if expected_files:
        for filename in gs_files.keys():
            if filename not in expected_files:
                return False

    return True


def extract_gs_files_from_reasoning(
    reasoning_text: str, expected_files: list[str], debug: bool = False
) -> dict[str, str]:
    """从 reasoning_content 强制提取 .gs 文件内容。"""
    extracted: dict[str, str] = {}
    if not reasoning_text or not expected_files:
        return extracted

    boundary = "|".join(re.escape(name) for name in expected_files)

    for filename in expected_files:
        # 模式1: "filename.gs": "...escaped..."
        pattern_json = rf'"{re.escape(filename)}"\s*:\s*"((?:\\.|[^"\\])*)"'
        match_json = re.search(pattern_json, reasoning_text, flags=re.DOTALL)
        if match_json:
            code = normalize_extracted_code(match_json.group(1))
            if len(code) >= 10 and looks_like_gs_program(code):
                extracted[filename] = code
                continue

        # 模式2: 文件段落中的 Snippet: `...`
        pattern_snippet = (
            rf'{re.escape(filename)}[\s\S]*?Snippet:\s*`([^`]+)`'
            rf'(?=[\s\S]*?(?:' + "|".join(re.escape(name) for name in expected_files) + r')|\Z)'
        )
        match_snippet = re.search(pattern_snippet, reasoning_text, flags=re.IGNORECASE)
        if match_snippet:
            code = normalize_extracted_code(match_snippet.group(1).replace("...", ""))
            if len(code) >= 10 and looks_like_gs_program(code):
                extracted[filename] = code
                continue

        # 模式3: filename 后紧跟 markdown 代码块
        pattern_fenced = rf'{re.escape(filename)}\s*[:：]?\s*```(?:gs|goboscript)?\s*(.*?)```'
        match_fenced = re.search(pattern_fenced, reasoning_text, flags=re.DOTALL | re.IGNORECASE)
        if match_fenced:
            code = normalize_extracted_code(match_fenced.group(1))
            if len(code) >= 10 and looks_like_gs_program(code):
                extracted[filename] = code
                continue

        # 模式4: filename: 到下一个 filename 边界的自由文本片段
        pattern_inline = rf'{re.escape(filename)}\s*[:：]\s*(.*?)(?=\n\s*(?:{boundary})\s*[:：]|\Z)'
        match_inline = re.search(pattern_inline, reasoning_text, flags=re.DOTALL)
        if match_inline:
            candidate = match_inline.group(1)
            candidate = re.sub(r'```(?:gs|goboscript|json)?', '', candidate, flags=re.IGNORECASE)
            candidate = candidate.replace('```', '')
            code = normalize_extracted_code(candidate)
            if len(code) >= 10 and looks_like_gs_program(code):
                extracted[filename] = code

    if debug:
        print(f"  [DEBUG] 强制提取命中 {len(extracted)}/{len(expected_files)} 个文件")

    return extracted


def align_gs_files_to_expected(
    gs_files: dict[str, str], expected_files: list[str], debug: bool = False
) -> dict[str, str]:
    """将模型返回文件名对齐到项目期望文件名，并过滤无关文件。"""
    if not expected_files:
        return gs_files

    aligned: dict[str, str] = {}
    expected_lower_map = {name.lower(): name for name in expected_files}

    alias_to_expected: dict[str, str] = {}
    for expected in expected_files:
        stem = expected[:-3].lower() if expected.lower().endswith(".gs") else expected.lower()
        alias_to_expected[stem] = expected
        alias_to_expected[f"{stem}.gs"] = expected

    alias_to_expected.update(
        {
            "catcher": "Bowl.gs",
            "catcher.gs": "Bowl.gs",
            "player": "Bowl.gs",
            "player.gs": "Bowl.gs",
            "bowl": "Bowl.gs",
            "bowl.gs": "Bowl.gs",
            "apple": "Apple.gs",
            "apple.gs": "Apple.gs",
            "banana": "Bananas.gs",
            "banana.gs": "Bananas.gs",
            "bananas": "Bananas.gs",
            "bananas.gs": "Bananas.gs",
        }
    )

    for filename, code in gs_files.items():
        lower_name = filename.lower().strip()
        target = expected_lower_map.get(lower_name)

        if target is None:
            target = alias_to_expected.get(lower_name)

        if target and target in expected_files:
            aligned[target] = code
        elif debug:
            print(f"  [DEBUG] 跳过非期望文件: {filename}")

    return aligned


def is_valid_gs_filename(filename: str) -> bool:
    """检查文件名是否是有效的GS文件。"""
    name = filename.strip().lower()
    return name.endswith(".gs")


def is_valid_gs_code(code: str) -> bool:
    """
    检查代码是否看起来像有效的GS代码。
    返回 True 如果代码包含GS关键字或代码块。
    """
    if not code or len(code.strip()) < 10:
        return False

    if is_reasoning_contaminated_text(code):
        return False

    code_lower = code.lower()

    # 检查常见GS关键字
    has_keyword = any(kw in code_lower for kw in GS_KEYWORD_LIST)

    # 检查块结构（通常包含"end", "}", 或其他块结构）
    has_blocks = "end" in code_lower or "{" in code or "}" in code

    # 检查注释或代码结构
    has_structure = "//" in code or "/*" in code or has_blocks or ";" in code

    return (has_keyword or has_blocks) and has_structure


def validate_gs_content(
    gs_files: dict[str, str], project_name: str, strict: bool = False
) -> tuple[dict[str, str], list[str]]:
    """
    验证gs_files字典中的内容，返回有效的文件和警告列表。
    """
    warnings = []
    valid_files = {}

    for filename, code in gs_files.items():
        # 检查文件名
        if not is_valid_gs_filename(filename):
            if not filename.endswith(".gs"):
                filename = f"{filename}.gs"
            else:
                warnings.append(
                    f"    ⚠ {filename} - 不是有效的GS文件名（应以.gs结尾）"
                )
                continue

        # 检查代码内容
        if not isinstance(code, str):
            warnings.append(f"    ⚠ {filename} - 代码内容不是字符串类型")
            continue

        if len(code.strip()) == 0:
            warnings.append(f"    ⚠ {filename} - 代码内容为空")
            continue

        # 检查代码有效性
        if not is_valid_gs_code(code):
            warnings.append(
                f"    ⚠ {filename} - 代码不看起来像有效的GS代码（缺少关键字或块结构）"
            )
            # 即使不完美也继续处理
        
        valid_files[filename] = code

    return valid_files, warnings


def load_model_config(config_file: Path | None = None) -> dict[str, Any]:
    """从配置文件或环境变量加载模型配置。"""
    fallback_models_env = os.getenv("FALLBACK_MODELS", "").strip()
    fallback_models = (
        [m.strip() for m in fallback_models_env.split(",") if m.strip()]
        if fallback_models_env
        else list(FALLBACK_MODELS)
    )

    config = {
        "api_key": os.getenv("MODEL_API_KEY", MODEL_API_KEY),
        "model_name": os.getenv("MODEL_NAME", MODEL_NAME),
        "api_endpoint": os.getenv("MODEL_API_ENDPOINT", MODEL_API_ENDPOINT),
        "fallback_models": fallback_models,
    }

    if config_file and config_file.exists():
        with open(config_file, "r", encoding="utf-8") as f:
            file_config = json.load(f)
            config.update(file_config)

    # 检查必要的配置
    if (
        config["api_key"] == "your-api-key-here"
        or config["model_name"] == "your-model-name-here"
    ):
        raise ValueError(
            "请在脚本中填入MODEL_API_KEY和MODEL_NAME，或通过环境变量/配置文件提供。"
        )

    return config


def fetch_gs_content_from_model(
    project_name: str,
    config: dict[str, Any],
    debug: bool = False,
    expected_files: list[str] | None = None,
    prompt: str | None = None,
) -> dict[str, str] | None:
    """
    从微调模型获取指定项目的所有gs文件内容。
    
    特别支持 Qwen/Qwen3.5-27B 的推理模式（从 reasoning_content 中提取）
    """
    headers = {
        "Authorization": f"Bearer {config['api_key']}",
        "Content-Type": "application/json",
    }

    if prompt is None:
        prompt = (
            f"Task: Generate GoboScript (GS) source code for the game project '{project_name}'.\n\n"
            f"Instructions:\n"
            f"1. Return ONLY a JSON object (no other text before or after)\n"
            f"2. Keys are filenames with .gs extension\n"
            f"3. Values are complete, valid GoboScript code\n"
            f"4. GoboScript syntax includes: set_x, set_y, set_size, var, onflag, until, repeat\n\n"
            f"Example format:\n"
            f'{{"Apple.gs": "set_x 0;\\nset_y 100;\\nvar speed = 5;\\nonflag {{ until false {{ change_y -1; }} }}", "stage.gs": "var score = 0;"}}\n\n'
            f"Now generate all .gs files for '{project_name}' project.\n"
            f"Return ONLY the JSON object, nothing else."
        )

    model_candidates = [config["model_name"]]
    fallback_models = config.get("fallback_models", [])
    if isinstance(fallback_models, list):
        for fallback_model in fallback_models:
            if fallback_model and fallback_model not in model_candidates:
                model_candidates.append(fallback_model)

    best_files: dict[str, str] = {}
    expected_count = len(expected_files) if expected_files else 0

    def merge_candidate(candidate: dict[str, str], model_name: str, source: str) -> bool:
        nonlocal best_files
        if not candidate:
            return False

        if not is_reasonable_gs_candidate(candidate, expected_files):
            print(f"  [Warning] 忽略低质量候选结果 ({model_name}, {source})")
            return False

        merged = dict(best_files)
        merged.update(candidate)

        if len(merged) > len(best_files):
            best_files = merged
            print(
                f"  [Parsed] {source} 获取到 {len(candidate)} 个文件，累计 {len(best_files)} 个 ({model_name})"
            )

        if expected_count > 0 and len(best_files) >= expected_count:
            return True

        if expected_count > 0:
            print(
                f"  [Info] 当前仅覆盖 {len(best_files)}/{expected_count} 个期望文件，继续尝试下一个模型"
            )
        return False

    for model_name in model_candidates:
        try:
            payload = {
                "model": model_name,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.5,
                "max_tokens": 2000,
            }

            print(f"  [Fetching] 从模型获取 {project_name} 的gs文件... ({model_name})")
            response = requests.post(
                config["api_endpoint"], json=payload, headers=headers, timeout=120
            )
            response.raise_for_status()

            response_data = response.json()

            if debug:
                print(f"  [DEBUG] API响应状态码({model_name}): {response.status_code}")

            if "choices" in response_data and len(response_data["choices"]) > 0:
                choice = response_data["choices"][0]
                message = choice.get("message", {})
                
                # Defensive: ensure message is a dict, not None
                if not isinstance(message, dict):
                    message = {}

                # Ensure content/reasoning are strings, not None
                content = (message.get("content") or "").strip()
                reasoning = (message.get("reasoning_content") or "").strip()

                if debug:
                    print(f"  [DEBUG] content 字段字符数({model_name}): {len(content)}")
                    print(f"  [DEBUG] reasoning_content 字段字符数({model_name}): {len(reasoning)}")

                if content:
                    if debug:
                        print(f"  [DEBUG] 尝试解析 content 字段({model_name})...")

                    if expected_files:
                        block_files = extract_gs_files_from_blocks(content, expected_files, debug=debug)
                        if block_files:
                            block_files = align_gs_files_to_expected(block_files, expected_files, debug=debug)
                            valid_files, warnings = validate_gs_content(block_files, project_name)
                            for warning in warnings:
                                print(warning)
                            if valid_files:
                                if merge_candidate(valid_files, model_name, "从 content 分段格式"):
                                    return best_files

                    try:
                        gs_files = json.loads(content)
                        if isinstance(gs_files, dict) and len(gs_files) > 0:
                            if expected_files:
                                gs_files = align_gs_files_to_expected(gs_files, expected_files, debug=debug)
                            valid_files, warnings = validate_gs_content(gs_files, project_name)
                            for warning in warnings:
                                print(warning)
                            if valid_files:
                                if merge_candidate(valid_files, model_name, "从 content"):
                                    return best_files
                    except json.JSONDecodeError as e:
                        if debug:
                            print(f"  [DEBUG] content JSON 解析失败({model_name}): {e}")

                if reasoning:
                    if expected_files:
                        if debug:
                            print(f"  [DEBUG] 尝试从 reasoning_content 分段格式提取({model_name})...")
                        block_files = extract_gs_files_from_blocks(reasoning, expected_files, debug=debug)
                        if block_files:
                            block_files = align_gs_files_to_expected(block_files, expected_files, debug=debug)
                            valid_files, warnings = validate_gs_content(block_files, project_name)
                            for warning in warnings:
                                print(warning)
                            if valid_files:
                                if merge_candidate(valid_files, model_name, "从 reasoning_content 分段格式"):
                                    return best_files

                    if debug:
                        print(f"  [DEBUG] 尝试从 reasoning_content 中提取 JSON({model_name})...")
                    gs_files = extract_json_from_reasoning(reasoning)
                    if gs_files and isinstance(gs_files, dict) and len(gs_files) > 0:
                        if expected_files:
                            gs_files = align_gs_files_to_expected(gs_files, expected_files, debug=debug)
                        valid_files, warnings = validate_gs_content(gs_files, project_name)
                        for warning in warnings:
                            print(warning)
                        if valid_files:
                            if merge_candidate(valid_files, model_name, "从 reasoning_content"):
                                return best_files
                        else:
                            print(f"  [Warning] 提取到数据但验证失败 ({model_name})")

                    if expected_files:
                        if debug:
                            print(f"  [DEBUG] 尝试按文件名强制提取代码段({model_name})...")
                        forced_files = extract_gs_files_from_reasoning(
                            reasoning, expected_files, debug=debug
                        )
                        if forced_files:
                            forced_files = align_gs_files_to_expected(
                                forced_files, expected_files, debug=debug
                            )
                            valid_files, warnings = validate_gs_content(forced_files, project_name)
                            for warning in warnings:
                                print(warning)
                            if valid_files:
                                if merge_candidate(valid_files, model_name, "从 reasoning_content 强制提取"):
                                    return best_files

                print(f"  [Warning] 模型输出不可解析，尝试下一个模型 ({model_name})")
                continue

            print(f"  [Error] 模型返回格式异常，缺少 choices 字段 ({model_name})")

        except requests.exceptions.RequestException as e:
            print(f"  [Error] 网络请求失败 ({model_name}): {e}")
        except Exception as e:
            print(f"  [Error] 处理模型响应时出错 ({model_name}): {e}")
            if debug:
                import traceback
                traceback.print_exc()

    if best_files:
        print(f"  [Warning] 未覆盖全部期望文件，返回当前最佳结果: {list(best_files.keys())}")
        return best_files

    print(f"  [Warning] 所有候选模型均未返回可解析内容")
    return None


def write_gs_files(project_dir: Path, gs_content: dict[str, str]) -> tuple[list[str], list[tuple[str, str]]]:
    """
    将从模型获取的gs文件内容写入到对应的项目目录。
    """
    written_files = []
    skipped_files = []

    for filename, content in gs_content.items():
        # 确保文件名以.gs结尾
        if not filename.endswith(".gs"):
            filename = f"{filename}.gs"

        file_path = project_dir / filename

        try:
            # 写入文件
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(content)
            written_files.append(filename)
            print(f"    [OK] 写入: {filename}")
        except Exception as e:
            skipped_files.append((filename, str(e)))
            print(f"    [FAIL] 失败: {filename} - {e}")

    return written_files, skipped_files


def iter_projects(data_dir: Path) -> list[Path]:
    """遍历所有包含goboscript.toml的项目目录。"""
    projects: list[Path] = []
    for entry in sorted(data_dir.iterdir()):
        if entry.is_dir() and entry.joinpath("goboscript.toml").exists():
            projects.append(entry)
    return projects


def resolve_project_targets(targets: list[Path]) -> list[Path]:
    """将命令行 targets 展开为具体项目目录（支持传项目目录或项目父目录）。"""
    resolved: list[Path] = []
    seen: set[Path] = set()

    for target in targets:
        path = target.resolve()
        if not path.exists() or not path.is_dir():
            continue

        if path.joinpath("goboscript.toml").exists():
            if path not in seen:
                seen.add(path)
                resolved.append(path)
            continue

        for child in sorted(path.iterdir()):
            if child.is_dir() and child.joinpath("goboscript.toml").exists() and child not in seen:
                seen.add(child)
                resolved.append(child)

    return resolved


def process_projects(
    data_dir: Path, projects: list[Path] | None, config: dict[str, Any], debug: bool = False
) -> None:
    """处理所有项目，从模型获取并写入gs文件。"""
    if projects is None:
        projects = iter_projects(data_dir)

    if not projects:
        print("[Warning] 没有找到任何gs项目。")
        return

    print(f"\n开始处理 {len(projects)} 个项目...\n")

    success_count = 0
    failure_count = 0

    for project_dir in projects:
        project_name = project_dir.name
        print(f"[{project_name}]")
        expected_files = get_expected_gs_files(project_dir)
        asset_files = scan_project_assets(project_dir)
        gs_summaries = summarize_existing_gs_files(project_dir, expected_files)
        project_prompt = build_project_prompt(
            project_name,
            expected_files,
            asset_files,
            gs_summaries,
        )

        if debug and expected_files:
            print(f"  [DEBUG] 期望文件: {expected_files}")
        if debug:
            print(f"  [DEBUG] 扫描到 assets 资源数: {len(asset_files)}")
            print(f"  [DEBUG] 提示词长度: {len(project_prompt)}")

        # 从模型获取gs文件内容
        gs_content = fetch_gs_content_from_model(
            project_name,
            config,
            debug=debug,
            expected_files=expected_files,
            prompt=project_prompt,
        )

        if gs_content is None:
            print(f"  [Failed] 无法从模型获取内容\n")
            failure_count += 1
            continue

        print(f"  [Fetched] 获取到 {len(gs_content)} 个文件的内容")

        # 写入gs文件到项目目录
        written_files, skipped_files = write_gs_files(project_dir, gs_content)

        if written_files:
            print(
                f"  [Success] 成功写入 {len(written_files)} 个文件\n"
            )
            success_count += 1
        else:
            print(f"  [Failed] 没有文件被成功写入\n")
            failure_count += 1

    print("=" * 60)
    print(f"处理完成: 成功 {success_count}, 失败 {failure_count}")
    print("=" * 60)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="从微调模型提取生成的gs文件并写入到项目中"
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path(__file__).resolve().parent.parent.parent / "data" / "gs_Files",
        help="项目所在目录 (默认: data/gs_Files)",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="模型配置文件路径 (可选，支持JSON格式)",
    )
    parser.add_argument(
        "--api-key",
        type=str,
        default=None,
        help="模型API密钥 (可选，覆盖脚本配置)",
    )
    parser.add_argument(
        "--model-name",
        type=str,
        default=None,
        help="微调模型名称 (可选，覆盖脚本配置)",
    )
    parser.add_argument(
        "--api-endpoint",
        type=str,
        default=None,
        help="模型API端点 (可选，覆盖脚本配置)",
    )
    parser.add_argument(
        "--fallback-models",
        type=str,
        default=None,
        help="后备模型列表，逗号分隔；主模型失败时按顺序重试",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="启用调试模式，显示详细的API响应和诊断信息",
    )
    parser.add_argument(
        "project",
        nargs="*",
        type=Path,
        help="指定要处理的项目目录 (可选，不指定则处理所有项目)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    try:
        # 加载配置
        config = load_model_config(args.config)

        # 命令行参数覆盖配置
        if args.api_key:
            config["api_key"] = args.api_key
        if args.model_name:
            config["model_name"] = args.model_name
        if args.api_endpoint:
            config["api_endpoint"] = args.api_endpoint
        if args.fallback_models is not None:
            config["fallback_models"] = [
                model.strip()
                for model in args.fallback_models.split(",")
                if model.strip()
            ]

        # 验证data目录
        data_dir: Path = args.data_dir
        if not data_dir.exists():
            print(f"[Error] 数据目录不存在: {data_dir}")
            return 1

        # 处理项目
        projects = resolve_project_targets(args.project) if args.project else None
        process_projects(data_dir, projects, config, debug=args.debug)

        return 0

    except ValueError as e:
        print(f"[Error] 配置错误: {e}")
        return 1
    except Exception as e:
        print(f"[Error] 发生错误: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
