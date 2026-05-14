#!/usr/bin/env python3
"""Generate GS files once, then compile+repair only if errors occur."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import requests

try:
    from fetch_from_model_v2 import MODEL_API_ENDPOINT, MODEL_API_KEY, MODEL_NAME
except Exception:
    MODEL_API_ENDPOINT = "https://api.ikuncode.cc/v1/chat/completions"
    MODEL_API_KEY = ""
    MODEL_NAME = "gemini-3.1-pro-preview"


def parse_args() -> argparse.Namespace:
    default_data_dir = Path(__file__).resolve().parent.parent.parent / "data" / "gs_Files"
    parser = argparse.ArgumentParser(
        description="Generate GS files once, then compile+repair only on errors"
    )
    parser.add_argument(
        "project",
        nargs="*",
        type=Path,
        help="Project dirs or parent dirs; if omitted, scan --data-dir",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=default_data_dir,
        help="Directory containing goboscript projects for batch mode",
    )
    parser.add_argument("--max-retries", type=int, default=6, help="Max repair attempts per project")
    parser.add_argument("--api-endpoint", default=MODEL_API_ENDPOINT)
    parser.add_argument("--api-key", default=MODEL_API_KEY)
    parser.add_argument("--model", default=MODEL_NAME)
    parser.add_argument("--debug", action="store_true")
    return parser.parse_args()


def iter_projects(data_dir: Path) -> list[Path]:
    projects: list[Path] = []
    for entry in sorted(data_dir.iterdir()):
        if entry.is_dir() and entry.joinpath("goboscript.toml").exists():
            projects.append(entry)
    return projects


def resolve_project_targets(targets: list[Path]) -> list[Path]:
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


def run_generation(data_dir: Path) -> int:
    """Single generation pass for all projects under data_dir."""
    script = Path(__file__).resolve().parent / "fetch_from_model_v2.py"
    cmd = [sys.executable, str(script), "--data-dir", str(data_dir), "--debug"]
    print(f"[gen-repair] Generate all projects: {' '.join(cmd)}")
    result = subprocess.run(cmd)
    return result.returncode


def run_compile(project_dir: Path) -> tuple[int, str]:
    script = Path(__file__).resolve().parent / "batch_build.py"
    output_dir = Path(__file__).resolve().parent.parent.parent / "output"
    cmd = [sys.executable, str(script), str(project_dir), "--output-dir", str(output_dir)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    output = (result.stdout or "") + "\n" + (result.stderr or "")
    return result.returncode, output


def _resolve_error_path(raw_path: str, project_dir: Path) -> Path | None:
    path_candidate = Path(raw_path.strip())
    if path_candidate.exists():
        return path_candidate

    joined = project_dir.parent.parent / path_candidate
    if joined.exists():
        return joined

    joined2 = project_dir / path_candidate.name
    if joined2.exists():
        return joined2

    for gs in project_dir.glob("*.gs"):
        if gs.name.lower() == path_candidate.name.lower():
            return gs
    return None


def parse_compile_errors(output: str, project_dir: Path) -> list[dict[str, Any]]:
    parsed: list[dict[str, Any]] = []
    last_error_message = "compile error"

    for raw_line in output.splitlines():
        line_text = raw_line.strip()
        if not line_text:
            continue

        msg_hit = re.search(r"error:\s*(.+)", line_text)
        if msg_hit:
            last_error_message = msg_hit.group(1).strip() or last_error_message
            continue

        loc_hit = re.search(r"([A-Za-z0-9_./\\-]+\.gs):(\d+):(\d+)", line_text)
        if not loc_hit:
            continue

        raw_path = loc_hit.group(1).strip()
        line = int(loc_hit.group(2))
        col = int(loc_hit.group(3))
        file_path = _resolve_error_path(raw_path, project_dir)
        if not file_path:
            continue

        parsed.append(
            {
                "file": file_path,
                "line": line,
                "col": col,
                "message": last_error_message,
                "raw": output,
            }
        )

    return parsed


def load_language_docs(language_dir: Path) -> dict[Path, str]:
    docs: dict[Path, str] = {}
    for md in sorted(language_dir.rglob("*.md")):
        try:
            docs[md] = md.read_text(encoding="utf-8")
        except Exception:
            continue
    return docs


def pick_relevant_docs(error_info: dict[str, Any], docs: dict[Path, str], limit: int = 4) -> list[tuple[Path, str]]:
    error_text = f"{error_info['message']}\n{error_info['raw']}".lower()
    file_text = ""
    try:
        file_text = Path(error_info["file"]).read_text(encoding="utf-8").lower()
    except Exception:
        pass

    tokens = set(re.findall(r"[a-zA-Z_][a-zA-Z0-9_]{2,}", error_text + "\n" + file_text))
    tokens.update({"syntax", "statement", "function", "operator"})

    scored: list[tuple[int, Path, str]] = []
    for path, content in docs.items():
        lower = content.lower()
        score = sum(1 for t in tokens if t in lower)
        if score > 0:
            scored.append((score, path, content))

    scored.sort(key=lambda x: x[0], reverse=True)
    top = scored[:limit]
    if not top and docs:
        fallback = []
        for path in sorted(docs.keys())[:limit]:
            fallback.append((1, path, docs[path]))
        top = fallback

    return [(p, c) for _, p, c in top]


def snippet_around_line(text: str, line: int, radius: int = 8) -> str:
    lines = text.splitlines()
    if not lines:
        return ""
    start = max(1, line - radius)
    end = min(len(lines), line + radius)
    out: list[str] = []
    for idx in range(start, end + 1):
        prefix = ">>" if idx == line else "  "
        out.append(f"{prefix} {idx:04d}: {lines[idx - 1]}")
    return "\n".join(out)


def build_fix_prompt(
    file_name: str,
    full_code: str,
    error_info: dict[str, Any],
    docs: list[tuple[Path, str]],
) -> str:
    doc_chunks: list[str] = []
    for path, content in docs:
        chunk = content[:2400]
        doc_chunks.append(f"[DOC: {path.name}]\n{chunk}")

    context = snippet_around_line(full_code, error_info["line"], radius=10)
    doc_text = "\n\n".join(doc_chunks)

    return (
        "你是 GoboScript 语法修复器。请仅返回修复后的完整单个 .gs 文件代码，不要解释，不要 markdown。\n"
        "目标：根据编译错误修复语法并保持原有游戏逻辑尽量不变。\n"
        "硬规则：\n"
        "1) 只输出代码。\n"
        "2) 每条语句必须以 ; 结束（块语句除外）。\n"
        "3) 不使用未定义或无效语法形式。\n"
        "4) 若某函数不合法，改为 language 文档中可用的等价写法。\n\n"
        f"文件名: {file_name}\n"
        f"编译错误: {error_info['message']}\n"
        f"错误位置: line={error_info['line']}, col={error_info['col']}\n\n"
        f"出错附近代码:\n{context}\n\n"
        f"完整当前代码:\n{full_code}\n\n"
        f"可参考语法文档片段:\n{doc_text}\n"
    )


def request_fix(prompt: str, api_endpoint: str, api_key: str, model: str, debug: bool = False) -> str | None:
    if not api_key:
        raise ValueError("API key is empty. Please set --api-key or update fetch_from_model_v2.py.")

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2,
        "max_tokens": 4096,
    }

    response = requests.post(api_endpoint, json=payload, headers=headers, timeout=180)
    if response.status_code != 200:
        if debug:
            print(f"[gen-repair][debug] API status: {response.status_code}")
            print(response.text[:400])
        return None

    data = response.json()
    choices = data.get("choices") or []
    if not choices:
        return None

    message = choices[0].get("message", {})
    content = (message.get("content") or "").strip()
    if not content:
        return None

    if content.startswith("```"):
        content = re.sub(r"^```[a-zA-Z0-9_-]*\n", "", content)
        content = re.sub(r"\n```$", "", content).strip()

    return content


def apply_fix(error_info: dict[str, Any], new_code: str, debug: bool = False) -> bool:
    file_path = Path(error_info["file"])
    if not new_code or len(new_code.strip()) < 10:
        return False

    old = file_path.read_text(encoding="utf-8")
    if new_code.strip() == old.strip():
        if debug:
            print("[gen-repair][debug] Fixed code unchanged; skip write")
        return False

    file_path.write_text(new_code.rstrip() + "\n", encoding="utf-8")
    return True


def repair_loop(project_dir: Path, args: argparse.Namespace, docs: dict[Path, str]) -> int:
    """Attempt to compile, and on failure, enter repair loop."""
    print(f"[gen-repair] Compiling {project_dir.name}...")

    for attempt in range(0, args.max_retries + 1):
        code, output = run_compile(project_dir)
        if code == 0:
            print(f"[gen-repair] {project_dir.name} compile success on attempt {attempt}.")
            return 0

        print(f"[gen-repair] {project_dir.name} compile failed on attempt {attempt}.")
        if attempt == 0:
            print(output)

        if attempt >= args.max_retries:
            print(f"[gen-repair] {project_dir.name} reached max retries.", file=sys.stderr)
            return code

        error_items = parse_compile_errors(output, project_dir)
        if not error_items:
            print(f"[gen-repair] {project_dir.name} cannot parse compile error; abort.", file=sys.stderr)
            return code

        error_info = error_items[0]

        gs_path = Path(error_info["file"])
        current_code = gs_path.read_text(encoding="utf-8")
        relevant_docs = pick_relevant_docs(error_info, docs, limit=4)
        prompt = build_fix_prompt(gs_path.name, current_code, error_info, relevant_docs)

        fixed = request_fix(
            prompt=prompt,
            api_endpoint=args.api_endpoint,
            api_key=args.api_key,
            model=args.model,
            debug=args.debug,
        )
        if not fixed:
            print(f"[gen-repair] {project_dir.name} model returned empty fix; abort.", file=sys.stderr)
            return code

        changed = apply_fix(error_info, fixed, debug=args.debug)
        if not changed:
            print(f"[gen-repair] {project_dir.name} no effective change applied; abort.", file=sys.stderr)
            return code

        print(f"[gen-repair] {project_dir.name} applied fix to {gs_path.name}, retrying...")

    return 1


def main() -> int:
    args = parse_args()

    data_dir = args.data_dir.resolve()
    if not data_dir.exists() and not args.project:
        print(f"[gen-repair] Data dir not found: {data_dir}", file=sys.stderr)
        return 1

    projects = resolve_project_targets(args.project) if args.project else iter_projects(data_dir)
    if not projects:
        print("[gen-repair] No goboscript projects found.", file=sys.stderr)
        return 1

    language_dir = Path(__file__).resolve().parent.parent / "language"
    if not language_dir.exists():
        print(f"[gen-repair] language folder not found: {language_dir}", file=sys.stderr)
        return 1

    print(f"[gen-repair] Phase 1: Generate all projects in {data_dir}")
    rc = run_generation(data_dir)
    if rc != 0:
        print(f"[gen-repair] Initial generation failed: {rc}", file=sys.stderr)
        return rc

    docs = load_language_docs(language_dir)
    if not docs:
        print("[gen-repair] No syntax docs loaded from language/", file=sys.stderr)
        return 1

    print(f"\n[gen-repair] Phase 2: Compile+repair each project")
    failed: list[str] = []
    for project_dir in projects:
        rc = repair_loop(project_dir, args, docs)
        if rc != 0:
            failed.append(project_dir.name)

    print("\n" + "=" * 60)
    print(f"[gen-repair] Total projects: {len(projects)}, failed: {len(failed)}")
    if failed:
        print(f"[gen-repair] Failed projects: {', '.join(failed)}")
    print("=" * 60)

    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
