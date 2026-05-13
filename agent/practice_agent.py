"""
PracticeAgent 流程编排 — 对齐 agent设计初案2 文档 §3-§6 / §11

基于"显式状态机 + 节点式编排"架构（§3.3 / §5）。
每个节点接收 AgentState、执行单一职责、返回更新后的 AgentState。

状态流转（§5.3）：
  INIT → LOAD_CONTEXT → CHECK_COMPLETENESS → RUN_EVALUATION
  → RUN_DIFF_ANALYSIS → CLASSIFY_PROBLEM → (条件分支)
  → GENERATE_FEEDBACK → UPDATE_MEMORY → DONE

决策规则（§6.4）：规则优先，模型补充。
输出格式（§11.9）：AgentFinalResponse JSON Schema。
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

from .auto_evaluator import compile_gs_project, evaluate_project, evaluate_single_file
from .config import AgentConfig
from .diff_analyzer import diff_gs_source, diff_project
from .llm_tools import (
    tool_explain_concept,
    tool_generate_encouragement,
    tool_generate_feedback,
)
from .report import (
    AgentFinalResponse,
    AgentState,
    AgentStatus,
    DecisionResult,
    DiffItem,
    DiffReportData,
    ErrorType,
    EvaluationReport,
    EvaluationResultData,
    MemorySnapshot,
    Severity,
    ToolName,
    ToolResult,
)

logger = logging.getLogger(__name__)


# ─── 错误类型 → 概念映射（§6.4 规则层）───

ERROR_CONCEPT_MAP: dict[str, str] = {
    ErrorType.WRONG_CONDITION.name: "条件表达式",
    ErrorType.WRONG_STRUCTURE.name: "控制结构",
    ErrorType.WRONG_OPERATOR.name: "运算符",
    ErrorType.MISSING_VARIABLE.name: "变量声明",
    ErrorType.WRONG_EVENT.name: "事件处理",
    ErrorType.WRONG_VALUE.name: "参数传递",
    ErrorType.MISSING_BLOCK.name: "积木块使用",
    ErrorType.WRONG_PROC.name: "自定义过程",
}


# ─── 节点函数：每个节点只做一件事（§11.3 / §11.6）───


def load_context(state: AgentState, config: AgentConfig) -> AgentState:
    """
    节点：加载题目与学生代码上下文（§11.3 load_context）

    只负责读取上下文，不做教学判断。
    """
    state.status = AgentStatus.LOAD_CONTEXT.value
    start = time.time()

    student_dir = Path(state.student_dir)
    answer_dir = Path(state.answer_dir) if state.answer_dir else None

    if not student_dir.exists():
        result = ToolResult(
            ok=False,
            tool_name=ToolName.LOAD_CONTEXT.value,
            error_message=f"学生工程目录不存在: {student_dir}",
            retryable=False,
            duration_ms=int((time.time() - start) * 1000),
        )
        state.record_tool(result)
        state.status = AgentStatus.FAILED.value
        return state

    state.student_files = sorted(f.name for f in student_dir.glob("*.gs"))
    state.has_toml = (student_dir / "goboscript.toml").exists()
    if not state.project_name:
        state.project_name = student_dir.name

    if answer_dir and answer_dir.exists():
        state.answer_files = sorted(f.name for f in answer_dir.glob("*.gs"))

    result = ToolResult(
        ok=True,
        tool_name=ToolName.LOAD_CONTEXT.value,
        payload={
            "student_files": state.student_files,
            "answer_files": state.answer_files,
            "has_toml": state.has_toml,
            "project_name": state.project_name,
        },
        duration_ms=int((time.time() - start) * 1000),
    )
    state.record_tool(result)
    logger.info(f"[load_context] 学生文件: {state.student_files}")
    return state


def check_completeness(state: AgentState) -> AgentState:
    """
    节点：检查信息完整性（§11.3 check_completeness / §5.4.1）

    只判断信息是否足够，不生成长反馈。
    信息不足时进入 NEED_CLARIFICATION。
    """
    state.status = AgentStatus.CHECK_COMPLETENESS.value
    start = time.time()

    missing = sorted(set(state.answer_files) - set(state.student_files))
    extra = sorted(set(state.student_files) - set(state.answer_files))
    common = sorted(set(state.student_files) & set(state.answer_files))

    is_complete = len(missing) == 0 and len(state.student_files) > 0

    if not is_complete and not state.student_files:
        state.status = AgentStatus.NEED_CLARIFICATION.value
        state.clarification_question = "未检测到学生代码文件，请确认提交内容。"
        result = ToolResult(
            ok=True,
            tool_name=ToolName.CHECK_COMPLETENESS.value,
            payload={"is_complete": False, "reason": "no_student_files"},
            duration_ms=int((time.time() - start) * 1000),
        )
        state.record_tool(result)
        return state

    result = ToolResult(
        ok=True,
        tool_name=ToolName.CHECK_COMPLETENESS.value,
        payload={
            "is_complete": is_complete,
            "student_count": len(state.student_files),
            "answer_count": len(state.answer_files),
            "missing_files": missing,
            "extra_files": extra,
            "common_files": common,
        },
        duration_ms=int((time.time() - start) * 1000),
    )
    state.record_tool(result)

    if missing:
        logger.warning(f"[check_completeness] 缺失文件: {missing}")

    return state


def run_evaluation(state: AgentState, config: AgentConfig) -> AgentState:
    """
    节点：执行自动测评（§11.3 run_evaluation）

    只调用评测工具并写回结果，不解释结果。
    """
    state.status = AgentStatus.RUN_EVALUATION.value
    start = time.time()
    student_dir = Path(state.student_dir)
    answer_dir = Path(state.answer_dir) if state.answer_dir else None

    try:
        report = evaluate_project(student_dir, answer_dir, config)
        state.evaluation_report = report
        state.evaluation_result = EvaluationResultData(
            status="pass" if report.passed else "fail",
            exit_code=0 if report.passed else 1,
            execution_time_ms=int((time.time() - start) * 1000),
        )

        result = ToolResult(
            ok=True,
            tool_name=ToolName.RUN_EVALUATION.value,
            payload={
                "passed": report.passed,
                "score": report.score,
                "error_count": report.error_count,
                "warning_count": report.warning_count,
                "summary": report.summary,
            },
            duration_ms=int((time.time() - start) * 1000),
        )
    except Exception as e:
        logger.error(f"[run_evaluation] 评测异常: {e}")
        state.evaluation_result = EvaluationResultData(
            status="runtime_error", stderr=str(e),
        )
        result = ToolResult(
            ok=False,
            tool_name=ToolName.RUN_EVALUATION.value,
            error_message=str(e),
            retryable=True,
            duration_ms=int((time.time() - start) * 1000),
        )

    state.record_tool(result)
    return state


def run_diff_analysis(state: AgentState) -> AgentState:
    """
    节点：执行 AST 差异分析（§11.3 run_diff_analysis）

    只调用差异分析工具并写回报告，不做教学语言转换。
    """
    state.status = AgentStatus.RUN_DIFF_ANALYSIS.value
    start = time.time()
    student_dir = Path(state.student_dir)
    answer_dir = Path(state.answer_dir) if state.answer_dir else None

    if not answer_dir or not answer_dir.exists():
        result = ToolResult(
            ok=True,
            tool_name=ToolName.RUN_DIFF_ANALYSIS.value,
            payload={"skipped": True, "reason": "no_answer_dir"},
            duration_ms=int((time.time() - start) * 1000),
        )
        state.record_tool(result)
        return state

    try:
        diffs = diff_project(answer_dir, student_dir)
        state.diff_items = diffs

        error_diffs = [
            d for d in diffs
            if d.severity in (Severity.ERROR, Severity.CRITICAL)
        ]
        warning_diffs = [d for d in diffs if d.severity == Severity.WARNING]

        error_types = list({d.error_type.name for d in error_diffs})
        node_ids = [d.node_id for d in error_diffs if d.node_id]
        missing = [
            d.expected for d in diffs
            if d.error_type == ErrorType.MISSING_BLOCK and d.expected
        ]
        redundant = [
            d.actual for d in diffs
            if d.error_type == ErrorType.EXTRA_BLOCK and d.actual
        ]
        param_issues = [
            d.description for d in diffs
            if d.error_type == ErrorType.WRONG_VALUE
        ]
        logic_issues = [
            d.description for d in diffs
            if d.error_type in (
                ErrorType.WRONG_CONDITION, ErrorType.WRONG_OPERATOR,
                ErrorType.WRONG_STRUCTURE,
            )
        ]

        total = len(diffs)
        eq_score = 1.0 if total == 0 else max(
            0.0, 1.0 - len(error_diffs) * 0.15 - len(warning_diffs) * 0.05,
        )

        state.diff_report = DiffReportData(
            error_types=error_types,
            diff_summary=f"{len(error_diffs)} 个错误, {len(warning_diffs)} 个警告",
            node_ids=node_ids,
            equivalence_score=eq_score,
            missing_blocks=missing,
            redundant_blocks=redundant,
            parameter_issues=param_issues,
            logic_issues=logic_issues,
        )

        result = ToolResult(
            ok=True,
            tool_name=ToolName.RUN_DIFF_ANALYSIS.value,
            payload={
                "total_diffs": total,
                "error_count": len(error_diffs),
                "warning_count": len(warning_diffs),
                "equivalence_score": eq_score,
            },
            duration_ms=int((time.time() - start) * 1000),
        )
    except Exception as e:
        logger.error(f"[run_diff_analysis] 差异分析异常: {e}")
        result = ToolResult(
            ok=False,
            tool_name=ToolName.RUN_DIFF_ANALYSIS.value,
            error_message=str(e),
            retryable=True,
            duration_ms=int((time.time() - start) * 1000),
        )

    state.record_tool(result)
    return state


# ─── 决策辅助函数（§6.4 规则层）───


def _pick_primary_error_type(state: AgentState) -> str:
    """从差异报告中选出最关键的错误类型"""
    if state.diff_report.error_types:
        return state.diff_report.error_types[0]
    if state.diff_items:
        for d in state.diff_items:
            if d.severity in (Severity.ERROR, Severity.CRITICAL):
                return d.error_type.name
    return ""


def _is_repeated_error(
    error_type: str, memory: MemorySnapshot,
) -> bool:
    """判断当前错误是否为重复错误"""
    return error_type in memory.recent_error_types


def _next_feedback_level(previous_level: int, repeated: bool) -> int:
    """根据历史提示级别和是否重复决定下一级别"""
    if repeated and previous_level < 3:
        return previous_level + 1
    return previous_level


def _should_expand_with_knowledge(diff: DiffReportData) -> bool:
    """判断是否需要知识检索补充"""
    concept_errors = {
        "WRONG_CONDITION", "WRONG_STRUCTURE", "WRONG_OPERATOR",
        "MISSING_VARIABLE", "WRONG_EVENT",
    }
    return bool(set(diff.error_types) & concept_errors)


def classify_problem(state: AgentState) -> AgentState:
    """
    节点：问题分类与路径决策（§11.3 classify_problem / §11.7 伪代码）

    核心决策节点，负责根据评测结果、差异报告和历史记忆决定下一条路径。
    规则优先，模型补充（§6.4）。
    """
    state.status = AgentStatus.CLASSIFY_PROBLEM.value
    evaluation = state.evaluation_result
    diff = state.diff_report
    memory = state.memory_snapshot

    if evaluation.status == "pass" and diff.equivalence_score >= 0.95:
        state.decision_result = DecisionResult(
            decision="pass",
            confidence=0.95,
            primary_error_type="",
            feedback_level=1,
            pass_directly=True,
            student_feedback="代码正确，评测通过。",
        )
        return state

    primary_error_type = _pick_primary_error_type(state)
    repeated = _is_repeated_error(primary_error_type, memory)
    feedback_level = _next_feedback_level(
        previous_level=memory.recent_feedback_level,
        repeated=repeated,
    )

    need_rag = repeated or _should_expand_with_knowledge(diff)
    need_repair_validation = False

    state.need_rag = need_rag
    state.need_repair_validation = need_repair_validation
    state.feedback_level = feedback_level

    if need_rag:
        decision_type = "retrieve"
    else:
        decision_type = "feedback"

    state.decision_result = DecisionResult(
        decision=decision_type,
        confidence=0.8,
        primary_error_type=primary_error_type,
        feedback_level=feedback_level,
        need_rag=need_rag,
        need_repair_validation=need_repair_validation,
    )
    return state


def generate_feedback(state: AgentState, config: AgentConfig) -> AgentState:
    """
    节点：生成面向学生的反馈（§11.3 generate_feedback）

    只负责把已有结构化证据转成学生可读的反馈文本。
    通过时生成鼓励，未通过时生成引导性反馈。
    LLM 不可用时回退到模板。
    """
    state.status = AgentStatus.GENERATE_FEEDBACK.value
    start = time.time()
    decision = state.decision_result

    if decision.pass_directly:
        try:
            feedback = tool_generate_encouragement(state.project_name, config)
        except Exception:
            feedback = f"做得好！项目 {state.project_name} 评测通过。"
        state.decision_result.student_feedback = feedback
        result = ToolResult(
            ok=True,
            tool_name=ToolName.GENERATE_FEEDBACK.value,
            payload={"feedback_type": "encouragement"},
            duration_ms=int((time.time() - start) * 1000),
        )
        state.record_tool(result)
        return state

    report = state.evaluation_report
    if report:
        try:
            feedback = tool_generate_feedback(report, config)
        except Exception:
            feedback = _template_feedback(state)
    else:
        feedback = _template_feedback(state)

    if state.need_rag and state.retrieved_knowledge:
        feedback += "\n\n相关知识点：\n" + "\n".join(
            f"- {k}" for k in state.retrieved_knowledge[:3]
        )

    concept = ERROR_CONCEPT_MAP.get(decision.primary_error_type, "")
    if concept and decision.feedback_level >= 2:
        try:
            explanation = tool_explain_concept(concept, config=config)
            feedback += f"\n\n关于「{concept}」：\n{explanation}"
        except Exception:
            feedback += f"\n\n关于「{concept}」：建议回顾相关课程内容。"

    state.decision_result.student_feedback = feedback

    result = ToolResult(
        ok=True,
        tool_name=ToolName.GENERATE_FEEDBACK.value,
        payload={
            "feedback_type": "guidance",
            "feedback_level": state.feedback_level,
        },
        duration_ms=int((time.time() - start) * 1000),
    )
    state.record_tool(result)
    return state


def update_memory(state: AgentState) -> AgentState:
    """
    节点：更新记忆与画像（§11.3 update_memory / §9）

    只负责写入记忆、摘要与计数器，不生成额外业务判断。
    """
    state.status = AgentStatus.UPDATE_MEMORY.value
    memory = state.memory_snapshot
    decision = state.decision_result

    if decision.student_feedback:
        memory.recent_feedbacks.append(decision.student_feedback[:200])
        if len(memory.recent_feedbacks) > 5:
            memory.recent_feedbacks = memory.recent_feedbacks[-5:]

    if decision.primary_error_type:
        memory.recent_error_types.append(decision.primary_error_type)
        if len(memory.recent_error_types) > 10:
            memory.recent_error_types = memory.recent_error_types[-10:]

    memory.recent_feedback_level = state.feedback_level

    error_type = decision.primary_error_type
    if error_type and error_type in memory.recent_error_types[:-1]:
        memory.repeated_error_count += 1
        concept = ERROR_CONCEPT_MAP.get(error_type, error_type)
        if concept not in memory.weak_concepts:
            memory.weak_concepts.append(concept)

    state.memory_snapshot = memory
    state.status = AgentStatus.DONE.value
    return state


def _template_feedback(state: AgentState) -> str:
    """基于模板的反馈生成（LLM 不可用时的降级策略 §7.4）"""
    lines = [f"项目 {state.project_name} 评测未通过。"]

    report = state.evaluation_report
    if report:
        lines.append(
            f"发现 {report.error_count} 个错误，{report.warning_count} 个警告。"
        )
        features = report.get_error_features()
        if features:
            lines.append("主要问题：")
            for i, feat in enumerate(features[:3], 1):
                lines.append(f"  {i}. {feat.get('description', '')}")
                if feat.get("suggestion"):
                    lines.append(f"     提示：{feat['suggestion']}")
    elif state.diff_report.diff_summary:
        lines.append(f"差异分析：{state.diff_report.diff_summary}")

    lines.append("请检查以上问题后重新提交。")
    return "\n".join(lines)


def _build_final_response(state: AgentState) -> AgentFinalResponse:
    """从 AgentState 构建最终输出（§11.9）"""
    decision = state.decision_result
    report = state.evaluation_report

    eval_summary: dict[str, Any] = {}
    if report:
        eval_summary = {
            "status": "pass" if report.passed else "fail",
            "score": report.score,
            "error_count": report.error_count,
            "timeout_flag": state.evaluation_result.timeout_flag,
        }

    status_map = {
        AgentStatus.DONE.value: "done",
        AgentStatus.NEED_CLARIFICATION.value: "need_clarification",
        AgentStatus.FAILED.value: "failed",
    }

    return AgentFinalResponse(
        status=status_map.get(state.status, "done"),
        decision=decision.decision,
        primary_error_type=decision.primary_error_type,
        feedback_level=decision.feedback_level,
        highlight_node_ids=state.diff_report.node_ids[:20],
        student_feedback=decision.student_feedback,
        need_rag=state.need_rag,
        need_repair_validation=state.need_repair_validation,
        clarification_question=state.clarification_question,
        evaluation_summary=eval_summary,
        diff_summary=state.diff_report.diff_summary,
        tool_trace=[t.to_dict() for t in state.tool_trace],
        score=report.score if report else 0.0,
    )


# ─── 主控 Agent（§11.8 主链路伪代码）───


class PracticeAgent:
    """
    练习辅导 Agent — Phase 1 MVP（§4.1 主控 Agent）

    主控 Agent 是唯一对外暴露核心决策能力的 Agent。
    串联所有节点，驱动状态机流转（§5.3）：
      INIT → load_context → check_completeness → run_evaluation
      → run_diff_analysis → classify_problem → generate_feedback
      → update_memory → DONE

    输出符合 §11.9 JSON Schema 的 AgentFinalResponse。
    """

    def __init__(self, config: AgentConfig | None = None):
        self.config = config or AgentConfig()
        self.memory_store: dict[str, MemorySnapshot] = {}

    def _get_memory(self, session_id: str) -> MemorySnapshot:
        if session_id not in self.memory_store:
            self.memory_store[session_id] = MemorySnapshot()
        return self.memory_store[session_id]

    def run(self, state: AgentState) -> AgentState:
        """
        主链路编排（§11.8 run_agent 伪代码）

        按固定顺序执行节点，根据状态决定分支。
        """
        state.memory_snapshot = self._get_memory(state.session_id)

        state = load_context(state, self.config)
        if state.status == AgentStatus.FAILED.value:
            return state

        state = check_completeness(state)
        if state.status == AgentStatus.NEED_CLARIFICATION.value:
            return state

        state = run_evaluation(state, self.config)

        state = run_diff_analysis(state)

        state = classify_problem(state)

        state = generate_feedback(state, self.config)

        state = update_memory(state)

        self.memory_store[state.session_id] = state.memory_snapshot
        return state

    def process_submission(
        self,
        student_dir: Path,
        answer_dir: Path | None = None,
        session_id: str = "",
        task_id: str = "",
        user_id: str = "",
        project_name: str = "",
    ) -> AgentFinalResponse:
        """
        处理学生代码提交 — Agent 主入口
 
        构建初始 AgentState，执行主链路，返回 AgentFinalResponse。
        """
        if not project_name:
            project_name = student_dir.name

        state = AgentState(
            task_id=task_id or project_name,
            user_id=user_id,
            session_id=session_id or project_name,
            student_dir=str(student_dir),
            answer_dir=str(answer_dir) if answer_dir else "",
            project_name=project_name,
        )

        state = self.run(state)
        state.final_response = _build_final_response(state).to_dict()

        logger.info(
            f"[Agent] {project_name}: "
            f"status={state.status}, "
            f"decision={state.decision_result.decision}, "
            f"score={state.evaluation_report.score if state.evaluation_report else 0}"
        )

        return _build_final_response(state)
