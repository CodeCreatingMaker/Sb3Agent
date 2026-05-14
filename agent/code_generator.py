"""
代码生成流水线 — sb3 → gs → AI 代码生成 → sb3

将 sb2gs、AIToGs、gsTosb3 三个工具串联：
1. sb2gs: 将 .sb3 文件反编译为 gs 工程目录
2. AIToGs (fetch_from_model_v2): 调用微调模型为 gs 工程生成代码
3. gsTosb3 (goboscript build): 将 gs 工程编译回 .sb3 文件

各工具通过子进程调用各自的 venv，避免依赖冲突。
对外暴露 CodeGeneratorPipeline 类，供 Agent 直接调用。
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import AgentConfig, ModelConfig

logger = logging.getLogger(__name__)


@dataclass
class PipelineResult:
    success: bool = False
    output_sb3: Path | None = None
    gs_project_dir: Path | None = None
    generated_files: list[str] = field(default_factory=list)
    compile_stdout: str = ""
    compile_stderr: str = ""
    error_message: str = ""
    duration_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "output_sb3": str(self.output_sb3) if self.output_sb3 else None,
            "gs_project_dir": str(self.gs_project_dir) if self.gs_project_dir else None,
            "generated_files": self.generated_files,
            "compile_stdout": self.compile_stdout,
            "compile_stderr": self.compile_stderr,
            "error_message": self.error_message,
            "duration_ms": self.duration_ms,
        }


class CodeGeneratorPipeline:
    """
    代码生成流水线

    用法:
        pipeline = CodeGeneratorPipeline(config)
        result = pipeline.run(Path("input.sb3"))
        result = pipeline.run_with_repair(Path("input.sb3"), max_retries=3)
    """

    def __init__(self, config: AgentConfig | None = None):
        self.config = config or AgentConfig()
        self._project_root = self.config.project_root
        self._sb2gs_python = self._resolve_sb2gs_python()
        self._gstosb3_python = self._project_root / "gsTosb3" / ".venv" / "Scripts" / "python.exe"

    def _resolve_sb2gs_python(self) -> Path:
        """按优先级查找可用的 sb2gs Python 解释器"""
        candidates = [
            Path(r"D:\AI\anaconda\envs\sb2gs_env\python.exe"),
            self._project_root / "sb2gs" / ".venv" / "Scripts" / "python.exe",
        ]
        for p in candidates:
            if p.exists():
                return p
        return candidates[0]

    def run(
        self,
        input_sb3: Path,
        output_sb3: Path | None = None,
        work_dir: Path | None = None,
        keep_work_dir: bool = False,
    ) -> PipelineResult:
        """
        执行完整流水线: sb3 → gs → AI 生成 → sb3

        Args:
            input_sb3: 输入的 .sb3 文件路径
            output_sb3: 输出的 .sb3 文件路径（默认同目录加 _generated 后缀）
            work_dir: 中间 gs 工程目录（默认使用临时目录）
            keep_work_dir: 是否保留中间工程目录
        """
        start = time.time()
        result = PipelineResult()

        if not input_sb3.exists():
            result.error_message = f"输入文件不存在: {input_sb3}"
            result.duration_ms = int((time.time() - start) * 1000)
            return result

        if output_sb3 is None:
            out_dir = self.config.output_dir
            out_dir.mkdir(parents=True, exist_ok=True)
            output_sb3 = out_dir / f"{input_sb3.stem}_generated.sb3"

        tmp_dir = None
        try:
            if work_dir:
                work_dir.mkdir(parents=True, exist_ok=True)
                gs_dir = work_dir
            else:
                tmp_dir = Path(tempfile.mkdtemp(prefix="codegen_"))
                gs_dir = tmp_dir / input_sb3.stem

            # Step 1: sb3 → gs
            logger.info(f"[pipeline] Step 1: 反编译 {input_sb3.name} → gs 工程")
            gs_dir = self._decompile_sb3(input_sb3, gs_dir)
            result.gs_project_dir = gs_dir

            # Step 2: AI 代码生成
            logger.info(f"[pipeline] Step 2: AI 代码生成 → {gs_dir.name}")
            generated = self._generate_code(gs_dir)
            result.generated_files = generated

            if not generated:
                result.error_message = "AI 代码生成失败：未生成任何文件"
                result.duration_ms = int((time.time() - start) * 1000)
                return result

            # Step 3: gs → sb3
            logger.info(f"[pipeline] Step 3: 编译 gs 工程 → {output_sb3.name}")
            compile_ok, stdout, stderr = self._compile_to_sb3(gs_dir, output_sb3)
            result.compile_stdout = stdout
            result.compile_stderr = stderr

            if compile_ok and output_sb3.exists():
                result.success = True
                result.output_sb3 = output_sb3
            else:
                result.error_message = f"编译失败: {stderr[:500]}"

        except Exception as e:
            logger.error(f"[pipeline] 流水线异常: {e}")
            result.error_message = str(e)
        finally:
            if tmp_dir and not keep_work_dir:
                shutil.rmtree(tmp_dir, ignore_errors=True)
            result.duration_ms = int((time.time() - start) * 1000)

        return result

    def run_with_repair(
        self,
        input_sb3: Path,
        output_sb3: Path | None = None,
        work_dir: Path | None = None,
        keep_work_dir: bool = False,
        max_retries: int = 3,
    ) -> PipelineResult:
        """
        带自动修复的流水线 — 编译失败时调用 LLM 修复再重试

        Args:
            input_sb3: 输入 .sb3 文件
            output_sb3: 输出 .sb3 文件
            work_dir: 中间工程目录
            keep_work_dir: 是否保留中间目录
            max_retries: 最大修复重试次数
        """
        start = time.time()
        result = PipelineResult()

        if not input_sb3.exists():
            result.error_message = f"输入文件不存在: {input_sb3}"
            result.duration_ms = int((time.time() - start) * 1000)
            return result

        if output_sb3 is None:
            out_dir = self.config.output_dir
            out_dir.mkdir(parents=True, exist_ok=True)
            output_sb3 = out_dir / f"{input_sb3.stem}_generated.sb3"

        tmp_dir = None
        try:
            if work_dir:
                work_dir.mkdir(parents=True, exist_ok=True)
                gs_dir = work_dir
            else:
                tmp_dir = Path(tempfile.mkdtemp(prefix="codegen_"))
                gs_dir = tmp_dir / input_sb3.stem

            # Step 1
            gs_dir = self._decompile_sb3(input_sb3, gs_dir)
            result.gs_project_dir = gs_dir

            # Step 2
            generated = self._generate_code(gs_dir)
            result.generated_files = generated
            if not generated:
                result.error_message = "AI 代码生成失败"
                result.duration_ms = int((time.time() - start) * 1000)
                return result

            # Step 3 with repair loop
            for attempt in range(max_retries + 1):
                compile_ok, stdout, stderr = self._compile_to_sb3(gs_dir, output_sb3)
                result.compile_stdout = stdout
                result.compile_stderr = stderr

                if compile_ok and output_sb3.exists():
                    result.success = True
                    result.output_sb3 = output_sb3
                    break

                if attempt < max_retries:
                    logger.info(
                        f"[pipeline] 编译失败 (尝试 {attempt+1}/{max_retries+1})，尝试修复..."
                    )
                    repaired = self._repair_compile_errors(gs_dir, stderr)
                    if not repaired:
                        result.error_message = f"修复失败: {stderr[:500]}"
                        break
                else:
                    result.error_message = f"编译失败且修复次数耗尽: {stderr[:500]}"

        except Exception as e:
            logger.error(f"[pipeline] 流水线异常: {e}")
            result.error_message = str(e)
        finally:
            if tmp_dir and not keep_work_dir:
                shutil.rmtree(tmp_dir, ignore_errors=True)
            result.duration_ms = int((time.time() - start) * 1000)

        return result

    # ─── Step implementations ───

    def _decompile_sb3(self, input_sb3: Path, output_dir: Path) -> Path:
        """Step 1: 通过 sb2gs venv 子进程反编译 sb3 为 gs 工程"""
        script = (
            "import sys; sys.path.insert(0, r'{src}'); "
            "from sb2gs.decompile import decompile; "
            "from pathlib import Path; "
            "decompile(Path(r'{input}'), Path(r'{output}'))"
        ).format(
            src=self._project_root / "sb2gs" / "src",
            input=input_sb3,
            output=output_dir,
        )

        proc = subprocess.run(
            [str(self._sb2gs_python), "-c", script],
            capture_output=True, text=True, timeout=120,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"sb2gs 反编译失败: {proc.stderr[:500]}")
        return output_dir

    def _generate_code(self, gs_dir: Path) -> list[str]:
        """Step 2: 通过 gsTosb3 venv 子进程调用 AI 生成代码"""
        ai_to_gs_dir = self.config.ai_to_gs_dir

        script = (
            "import sys, json; "
            "sys.path.insert(0, r'{ai_dir}'); "
            "from fetch_from_model_v2 import ("
            "build_project_prompt, fetch_gs_content_from_model, "
            "get_expected_gs_files, scan_project_assets, "
            "summarize_existing_gs_files, write_gs_files); "
            "from pathlib import Path; "
            "gs_dir = Path(r'{gs_dir}'); "
            "expected = get_expected_gs_files(gs_dir); "
            "assets = scan_project_assets(gs_dir); "
            "summaries = summarize_existing_gs_files(gs_dir, expected); "
            "prompt = build_project_prompt(gs_dir.name, expected, assets, summaries); "
            "cfg = json.loads(r'''{model_cfg}'''); "
            "content = fetch_gs_content_from_model(gs_dir.name, cfg, expected_files=expected, prompt=prompt); "
            "written, _ = write_gs_files(gs_dir, content) if content else ([], []); "
            "print(json.dumps(written))"
        ).format(
            ai_dir=ai_to_gs_dir,
            gs_dir=gs_dir,
            model_cfg=json.dumps({
                "api_key": self.config.model.api_key,
                "model_name": self.config.model.model_name,
                "api_endpoint": self.config.model.api_endpoint,
                "fallback_models": getattr(self.config.model, "fallback_models", []),
            }),
        )

        proc = subprocess.run(
            [str(self._gstosb3_python), "-c", script],
            capture_output=True, text=True, timeout=300,
        )
        if proc.returncode != 0:
            logger.error(f"[pipeline] AI 生成失败: {proc.stderr[:500]}")
            return []

        try:
            return json.loads(proc.stdout.strip())
        except (json.JSONDecodeError, ValueError):
            logger.error(f"[pipeline] 无法解析生成结果: {proc.stdout[:200]}")
            return []

    def _compile_to_sb3(
        self, gs_dir: Path, output_sb3: Path,
    ) -> tuple[bool, str, str]:
        """Step 3: 调用 goboscript 编译 gs 工程为 sb3"""
        binary = self.config.goboscript_bin
        if str(binary) in ("", ".") or not binary.exists():
            binary = self._project_root / "gsTosb3" / "goboscript.exe"

        if not binary.exists():
            return False, "", f"goboscript 编译器未找到: {binary}"

        output_sb3.parent.mkdir(parents=True, exist_ok=True)
        cmd = [str(binary), "build", str(gs_dir), "--output", str(output_sb3)]

        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=60,
            )
            return proc.returncode == 0, proc.stdout, proc.stderr
        except subprocess.TimeoutExpired:
            return False, "", "编译超时 (60s)"
        except Exception as e:
            return False, "", str(e)

    def _repair_compile_errors(self, gs_dir: Path, stderr: str) -> bool:
        """解析编译错误并调用 LLM 修复"""
        import re as _re

        error_pattern = _re.compile(r"([^\s:]+\.gs):(\d+):(\d+)")
        matches = error_pattern.findall(stderr)
        if not matches:
            return False

        repaired_any = False
        seen_files: set[str] = set()

        for filename, line_str, _col_str in matches:
            if filename in seen_files:
                continue
            seen_files.add(filename)

            file_path = gs_dir / filename
            if not file_path.exists():
                continue

            code = file_path.read_text(encoding="utf-8")
            error_line = int(line_str)

            lines = code.splitlines()
            ctx_start = max(0, error_line - 3)
            ctx_end = min(len(lines), error_line + 3)
            context_snippet = "\n".join(
                f"{i+1}: {lines[i]}" for i in range(ctx_start, ctx_end)
            )

            docs_text = self._load_repair_docs(stderr)

            prompt = (
                "你是 GoboScript 语法修复器。\n"
                "请修复以下编译错误，只返回修复后的完整 .gs 文件代码，不要解释。\n\n"
                f"文件: {filename}\n"
                f"错误信息:\n{stderr[:1500]}\n\n"
                f"错误位置附近代码:\n{context_snippet}\n\n"
                f"完整代码:\n{code}\n"
            )
            if docs_text:
                prompt += f"\n语法参考:\n{docs_text}\n"

            from .llm_tools import _call_llm

            fixed_code = _call_llm(
                prompt,
                system="你是 GoboScript 语法修复器。仅返回修复后的完整代码，无解释，无 markdown。",
                config=self.config.model,
            )

            if fixed_code and len(fixed_code.strip()) > 10:
                file_path.write_text(fixed_code.rstrip() + "\n", encoding="utf-8")
                repaired_any = True

        return repaired_any

    def _load_repair_docs(self, stderr: str, max_docs: int = 4) -> str:
        """根据错误信息加载相关语法文档"""
        docs_dir = self.config.language_docs_dir
        if str(docs_dir) in ("", ".") or not docs_dir.exists():
            return ""

        import re as _re

        keywords = set(_re.findall(r"[a-zA-Z_]\w{2,}", stderr[:500]))

        docs: list[tuple[int, str]] = []
        for md in sorted(docs_dir.rglob("*.md")):
            try:
                content = md.read_text(encoding="utf-8")
            except Exception:
                continue
            score = sum(1 for k in keywords if k.lower() in content.lower())
            if score > 0:
                docs.append((score, f"[{md.name}]\n{content[:2400]}"))

        docs.sort(key=lambda x: x[0], reverse=True)
        return "\n\n".join(text for _, text in docs[:max_docs])
