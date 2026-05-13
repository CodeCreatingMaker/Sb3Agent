"""
自动评测器

基于 Docker 容器池构建隔离沙盒，执行编译和运行评测：
1. 调用 goboscript 编译 gs -> sb3
2. 在 Docker 沙盒中执行生成的 JS 脚本
3. 捕获运行结果、异常、超时等状态
4. 结合差异分析器生成综合评测报告
"""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from .config import AgentConfig, EvaluatorConfig
from .diff_analyzer import diff_project, diff_gs_source
from .report import (
    CompileResult,
    DiffItem,
    ErrorType,
    EvaluationReport,
    ExecutionResult,
    Severity,
)


# ─── 编译器调用 ───

def compile_gs_project(
    project_dir: Path,
    output_path: Path | None = None,
    goboscript_bin: Path | None = None,
) -> CompileResult:
    """调用 goboscript 编译 gs 工程为 sb3"""
    if goboscript_bin is None:
        goboscript_bin = Path("goboscript.exe")

    if not goboscript_bin.exists():
        return CompileResult(
            success=False,
            errors=[{"message": f"goboscript 编译器未找到: {goboscript_bin}"}],
        )

    if output_path is None:
        output_path = project_dir / f"{project_dir.name}.sb3"

    cmd = [str(goboscript_bin), "build", str(project_dir), "--output", str(output_path)]

    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=60
        )
        raw_output = (result.stdout or "") + "\n" + (result.stderr or "")

        if result.returncode == 0:
            return CompileResult(
                success=True,
                output_path=str(output_path),
                raw_output=raw_output,
            )

        errors = _parse_compile_errors(raw_output, project_dir)
        return CompileResult(
            success=False,
            errors=errors,
            raw_output=raw_output,
        )

    except subprocess.TimeoutExpired:
        return CompileResult(
            success=False,
            errors=[{"message": "编译超时（60秒）"}],
        )
    except Exception as e:
        return CompileResult(
            success=False,
            errors=[{"message": f"编译异常: {e}"}],
        )


def _parse_compile_errors(output: str, project_dir: Path) -> list[dict[str, Any]]:
    """解析 goboscript 编译错误输出"""
    parsed: list[dict[str, Any]] = []
    last_error = "compile error"

    for raw_line in output.splitlines():
        line_text = raw_line.strip()
        if not line_text:
            continue

        msg_hit = re.search(r"error:\s*(.+)", line_text)
        if msg_hit:
            last_error = msg_hit.group(1).strip() or last_error
            continue

        loc_hit = re.search(r"([A-Za-z0-9_./\\-]+\.gs):(\d+):(\d+)", line_text)
        if not loc_hit:
            continue

        raw_path = loc_hit.group(1).strip()
        line = int(loc_hit.group(2))
        col = int(loc_hit.group(3))

        file_path = _resolve_error_path(raw_path, project_dir)
        parsed.append({
            "file": str(file_path or raw_path),
            "line": line,
            "col": col,
            "message": last_error,
        })

    return parsed


def _resolve_error_path(raw_path: str, project_dir: Path) -> Path | None:
    candidate = Path(raw_path.strip())
    if candidate.exists():
        return candidate
    joined = project_dir / candidate.name
    if joined.exists():
        return joined
    for gs in project_dir.glob("*.gs"):
        if gs.name.lower() == candidate.name.lower():
            return gs
    return None


# ─── Docker 沙盒执行 ───

def _check_docker_available() -> bool:
    try:
        result = subprocess.run(
            ["docker", "info"], capture_output=True, timeout=10
        )
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def execute_in_sandbox(
    script_content: str,
    config: EvaluatorConfig | None = None,
) -> ExecutionResult:
    """在 Docker 沙盒中执行 JS 脚本"""
    if config is None:
        config = EvaluatorConfig()

    if not _check_docker_available():
        return _execute_local_fallback(script_content, config)

    docker_cfg = config.docker

    with tempfile.TemporaryDirectory() as tmpdir:
        script_path = Path(tmpdir) / "run.js"
        script_path.write_text(script_content, encoding="utf-8")

        cmd = [
            "docker", "run", "--rm",
            "--memory", docker_cfg.memory_limit,
            "--cpu-period", str(docker_cfg.cpu_period),
            "--cpu-quota", str(docker_cfg.cpu_quota),
            "--pids-limit", str(docker_cfg.pids_limit),
            "--network", "none" if docker_cfg.network_disabled else "bridge",
            "-v", f"{tmpdir}:/workspace:ro",
            "-w", "/workspace",
            docker_cfg.image,
            "node", "--max-old-space-size=64", "run.js",
        ]

        start_time = time.time()
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=docker_cfg.timeout_seconds,
            )
            duration_ms = int((time.time() - start_time) * 1000)

            return ExecutionResult(
                success=result.returncode == 0,
                exit_code=result.returncode,
                stdout=result.stdout[:config.max_output_size],
                stderr=result.stderr[:config.max_output_size],
                duration_ms=duration_ms,
            )

        except subprocess.TimeoutExpired:
            duration_ms = int((time.time() - start_time) * 1000)
            subprocess.run(
                ["docker", "kill", "--signal=KILL"],
                capture_output=True, timeout=5,
            )
            return ExecutionResult(
                success=False,
                exit_code=-1,
                stderr="执行超时",
                timed_out=True,
                duration_ms=duration_ms,
            )
        except Exception as e:
            return ExecutionResult(
                success=False,
                exit_code=-1,
                stderr=f"沙盒执行异常: {e}",
            )


def _execute_local_fallback(
    script_content: str,
    config: EvaluatorConfig,
) -> ExecutionResult:
    """Docker 不可用时的本地 Node.js 回退执行"""
    with tempfile.TemporaryDirectory() as tmpdir:
        script_path = Path(tmpdir) / "run.js"
        script_path.write_text(script_content, encoding="utf-8")

        start_time = time.time()
        try:
            result = subprocess.run(
                ["node", "--max-old-space-size=64", str(script_path)],
                capture_output=True,
                text=True,
                timeout=config.max_execution_time,
            )
            duration_ms = int((time.time() - start_time) * 1000)

            return ExecutionResult(
                success=result.returncode == 0,
                exit_code=result.returncode,
                stdout=result.stdout[:config.max_output_size],
                stderr=result.stderr[:config.max_output_size],
                duration_ms=duration_ms,
            )
        except subprocess.TimeoutExpired:
            return ExecutionResult(
                success=False, exit_code=-1,
                stderr="执行超时", timed_out=True,
                duration_ms=int((time.time() - start_time) * 1000),
            )
        except FileNotFoundError:
            return ExecutionResult(
                success=False, exit_code=-1,
                stderr="Node.js 未安装",
            )


# ─── 综合评测 ───

def evaluate_project(
    student_dir: Path,
    answer_dir: Path | None = None,
    config: AgentConfig | None = None,
) -> EvaluationReport:
    """
    综合评测入口：
    1. 编译学生代码
    2. 如有标准答案，执行 AST 差异分析
    3. 生成评测报告
    """
    if config is None:
        config = AgentConfig()

    project_name = student_dir.name
    report = EvaluationReport(project_name=project_name, passed=False)

    compile_result = compile_gs_project(
        student_dir,
        goboscript_bin=config.goboscript_bin,
    )
    report.compile_result = compile_result

    if not compile_result.success:
        for err in compile_result.errors:
            report.diffs.append(DiffItem(
                error_type=ErrorType.COMPILE_ERROR,
                severity=Severity.CRITICAL,
                node_id=f"compile_{err.get('file', 'unknown')}",
                description=err.get("message", "编译错误"),
                file=err.get("file", ""),
                line=err.get("line", 0),
            ))
        report.summary = f"编译失败，共 {len(compile_result.errors)} 个错误"
        report.score = 0.0
        return report

    if answer_dir and answer_dir.exists():
        diff_items = diff_project(answer_dir, student_dir)
        report.diffs.extend(diff_items)

    error_count = report.error_count
    warning_count = report.warning_count
    total_issues = error_count + warning_count

    if total_issues == 0:
        report.passed = True
        report.score = 1.0
        report.summary = "代码正确，编译通过，与标准答案一致"
    else:
        report.score = max(0.0, 1.0 - (error_count * 0.15 + warning_count * 0.05))
        report.passed = error_count == 0
        report.summary = f"编译通过，但存在 {error_count} 个错误和 {warning_count} 个警告"

    return report


def evaluate_single_file(
    student_source: str,
    answer_source: str,
    filename: str = "code.gs",
) -> EvaluationReport:
    """评测单个 gs 文件（不需要编译）"""
    report = EvaluationReport(project_name=filename, passed=False)

    diff_items = diff_gs_source(answer_source, student_source, filename)
    report.diffs = diff_items

    error_count = report.error_count
    warning_count = report.warning_count

    if error_count == 0 and warning_count == 0:
        report.passed = True
        report.score = 1.0
        report.summary = "代码与标准答案一致"
    else:
        report.score = max(0.0, 1.0 - (error_count * 0.15 + warning_count * 0.05))
        report.passed = error_count == 0
        report.summary = f"存在 {error_count} 个错误和 {warning_count} 个警告"

    return report
