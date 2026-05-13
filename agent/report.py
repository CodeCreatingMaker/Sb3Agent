"""
结构化评测报告模型 + Agent 核心数据结构

评测侧：ErrorType, Severity, DiffItem, CompileResult, ExecutionResult, EvaluationReport
Agent 侧：AgentStatus, ToolResult, EvaluationResultData, DiffReportData,
          MemorySnapshot, DecisionResult, AgentState, AgentFinalResponse

数据结构设计遵循 agent设计初案2 文档第 5 / 11 节规范。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Literal


class ErrorType(Enum):
    MISSING_BLOCK = auto()       # 缺少积木块
    EXTRA_BLOCK = auto()         # 多余积木块
    WRONG_VALUE = auto()         # 参数值错误
    WRONG_ORDER = auto()         # 顺序错误
    WRONG_OPERATOR = auto()      # 运算符错误
    WRONG_CONDITION = auto()     # 条件表达式错误
    WRONG_STRUCTURE = auto()     # 控制结构错误（如 if 写成 repeat）
    MISSING_VARIABLE = auto()    # 缺少变量声明
    EXTRA_VARIABLE = auto()      # 多余变量声明
    WRONG_EVENT = auto()         # 事件类型错误
    WRONG_PROC = auto()          # 过程定义错误
    COMPILE_ERROR = auto()       # 编译错误
    RUNTIME_ERROR = auto()       # 运行时错误
    TIMEOUT = auto()             # 执行超时
    SEMANTIC_DIFF = auto()       # 语义差异（逻辑等价但写法不同）


class Severity(Enum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


@dataclass
class DiffItem:
    """单条差异记录"""
    error_type: ErrorType
    severity: Severity
    node_id: str                  # 对应的 AST 节点 ID，供前端高亮
    description: str              # 人类可读的差异描述
    expected: str = ""            # 期望值
    actual: str = ""              # 实际值
    file: str = ""                # 所在文件
    line: int = 0                 # 行号
    suggestion: str = ""          # 修复建议

    def to_dict(self) -> dict[str, Any]:
        return {
            "error_type": self.error_type.name,
            "severity": self.severity.value,
            "node_id": self.node_id,
            "description": self.description,
            "expected": self.expected,
            "actual": self.actual,
            "file": self.file,
            "line": self.line,
            "suggestion": self.suggestion,
        }


@dataclass
class CompileResult:
    """编译结果"""
    success: bool
    output_path: str = ""
    errors: list[dict[str, Any]] = field(default_factory=list)
    raw_output: str = ""


@dataclass
class ExecutionResult:
    """沙盒执行结果"""
    success: bool
    exit_code: int = 0
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    memory_exceeded: bool = False
    duration_ms: int = 0


@dataclass
class EvaluationReport:
    """完整评测报告"""
    project_name: str
    passed: bool
    score: float = 0.0            # 0.0 ~ 1.0
    compile_result: CompileResult | None = None
    execution_result: ExecutionResult | None = None
    diffs: list[DiffItem] = field(default_factory=list)
    summary: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def error_count(self) -> int:
        return sum(1 for d in self.diffs if d.severity in (Severity.ERROR, Severity.CRITICAL))

    @property
    def warning_count(self) -> int:
        return sum(1 for d in self.diffs if d.severity == Severity.WARNING)

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_name": self.project_name,
            "passed": self.passed,
            "score": self.score,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "summary": self.summary,
            "diffs": [d.to_dict() for d in self.diffs],
            "compile_result": {
                "success": self.compile_result.success,
                "errors": self.compile_result.errors,
            } if self.compile_result else None,
            "execution_result": {
                "success": self.execution_result.success,
                "timed_out": self.execution_result.timed_out,
                "duration_ms": self.execution_result.duration_ms,
            } if self.execution_result else None,
            "metadata": self.metadata,
        }

    def get_error_features(self) -> list[dict[str, str]]:
        """提取错误特征，供 Agent 决策使用"""
        features = []
        for d in self.diffs:
            if d.severity in (Severity.ERROR, Severity.CRITICAL):
                features.append({
                    "type": d.error_type.name,
                    "node_id": d.node_id,
                    "file": d.file,
                    "description": d.description,
                    "suggestion": d.suggestion,
                })
        return features


# ─── Agent 核心数据结构（对齐 agent设计初案2 文档 §5 / §11）───


class AgentStatus(Enum):
    """Agent 状态机状态（§5.2）"""
    INIT = "init"
    LOAD_CONTEXT = "load_context"
    CHECK_COMPLETENESS = "check_completeness"
    RUN_EVALUATION = "run_evaluation"
    RUN_DIFF_ANALYSIS = "run_diff_analysis"
    CLASSIFY_PROBLEM = "classify_problem"
    RETRIEVE_KNOWLEDGE = "retrieve_knowledge"
    GENERATE_FEEDBACK = "generate_feedback"
    GENERATE_REPAIR_CANDIDATE = "generate_repair_candidate"
    VALIDATE_REPAIR = "validate_repair"
    UPDATE_MEMORY = "update_memory"
    DONE = "done"
    NEED_CLARIFICATION = "need_clarification"
    FAILED = "failed"


class ToolName(Enum):
    """Agent 可调用的工具名称"""
    LOAD_CONTEXT = "load_context"
    CHECK_COMPLETENESS = "check_completeness"
    RUN_EVALUATION = "run_evaluation"
    RUN_DIFF_ANALYSIS = "run_diff_analysis"
    CLASSIFY_PROBLEM = "classify_problem"
    RETRIEVE_KNOWLEDGE = "retrieve_knowledge"
    GENERATE_FEEDBACK = "generate_feedback"
    GENERATE_REPAIR_CANDIDATE = "generate_repair_candidate"
    VALIDATE_REPAIR = "validate_repair"
    UPDATE_MEMORY = "update_memory"


@dataclass
class ToolResult:
    """
    统一工具执行结果（§11.4 ToolResult）

    所有工具节点返回此结构，包含成功/失败、可重试标记和结构化载荷。
    """
    ok: bool = True
    tool_name: str = ""
    retryable: bool = False
    error_code: str = ""
    error_message: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    duration_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        serializable = {}
        for k, v in self.payload.items():
            if hasattr(v, "to_dict"):
                serializable[k] = v.to_dict()
            elif isinstance(v, list) and v and hasattr(v[0], "to_dict"):
                serializable[k] = [
                    item.to_dict() if hasattr(item, "to_dict") else item
                    for item in v
                ]
            else:
                serializable[k] = v
        return {
            "ok": self.ok,
            "tool_name": self.tool_name,
            "retryable": self.retryable,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "payload": serializable,
            "duration_ms": self.duration_ms,
        }


@dataclass
class EvaluationResultData:
    """评测结果子对象（§11.4 AgentState.evaluation_result）"""
    status: str = "fail"
    stdout: str = ""
    stderr: str = ""
    exit_code: int | None = None
    execution_time_ms: int | None = None
    timeout_flag: bool = False
    execution_metrics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "stdout": self.stdout[:500],
            "stderr": self.stderr[:500],
            "exit_code": self.exit_code,
            "execution_time_ms": self.execution_time_ms,
            "timeout_flag": self.timeout_flag,
        }


@dataclass
class DiffReportData:
    """差异分析结果子对象（§11.4 AgentState.diff_report）"""
    error_types: list[str] = field(default_factory=list)
    diff_summary: str = ""
    node_ids: list[str] = field(default_factory=list)
    equivalence_score: float = 0.0
    missing_blocks: list[str] = field(default_factory=list)
    redundant_blocks: list[str] = field(default_factory=list)
    parameter_issues: list[str] = field(default_factory=list)
    logic_issues: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "error_types": self.error_types,
            "diff_summary": self.diff_summary,
            "node_ids": self.node_ids,
            "equivalence_score": self.equivalence_score,
            "missing_blocks": self.missing_blocks,
            "redundant_blocks": self.redundant_blocks,
            "parameter_issues": self.parameter_issues,
            "logic_issues": self.logic_issues,
        }


@dataclass
class MemorySnapshot:
    """记忆快照子对象（§11.4 AgentState.memory_snapshot / §9 上下文管理）"""
    recent_feedbacks: list[str] = field(default_factory=list)
    recent_error_types: list[str] = field(default_factory=list)
    recent_feedback_level: int = 1
    repeated_error_count: int = 0
    mastered_concepts: list[str] = field(default_factory=list)
    weak_concepts: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "recent_feedbacks": self.recent_feedbacks[-3:],
            "recent_error_types": self.recent_error_types[-5:],
            "recent_feedback_level": self.recent_feedback_level,
            "repeated_error_count": self.repeated_error_count,
            "mastered_concepts": self.mastered_concepts,
            "weak_concepts": self.weak_concepts,
        }


@dataclass
class DecisionResult:
    """
    主控 Agent 决策结果（§6 / §11.4 DecisionResult）

    由 classify_problem 节点产出，指导后续路径路由。
    """
    decision: str = "feedback"
    confidence: float = 0.0
    primary_error_type: str = ""
    feedback_level: int = 1
    need_rag: bool = False
    need_repair_validation: bool = False
    pass_directly: bool = False
    student_feedback: str = ""
    internal_reasoning_summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision": self.decision,
            "confidence": self.confidence,
            "primary_error_type": self.primary_error_type,
            "feedback_level": self.feedback_level,
            "need_rag": self.need_rag,
            "need_repair_validation": self.need_repair_validation,
            "pass_directly": self.pass_directly,
            "student_feedback": self.student_feedback,
            "internal_reasoning_summary": self.internal_reasoning_summary,
        }


@dataclass
class AgentState:
    """
    Agent 节点间传递的统一状态对象（§5 / §11.4 AgentState）

    每个节点接收 state、执行单一职责、返回更新后的 state。
    """
    status: str = "init"
    task_id: str = ""
    user_id: str = ""
    session_id: str = ""
    attempt_id: str | None = None

    student_code: str = ""
    student_ast: dict[str, Any] | None = None
    standard_ast: dict[str, Any] | None = None
    eval_cases: list[dict[str, Any]] = field(default_factory=list)
    knowledge_tags: list[str] = field(default_factory=list)

    student_dir: str = ""
    answer_dir: str = ""
    student_files: list[str] = field(default_factory=list)
    answer_files: list[str] = field(default_factory=list)
    project_name: str = ""
    has_toml: bool = False

    user_text: str = ""
    clarification_question: str = ""

    evaluation_result: EvaluationResultData = field(
        default_factory=EvaluationResultData,
    )
    evaluation_report: EvaluationReport | None = None
    diff_report: DiffReportData = field(default_factory=DiffReportData)
    diff_items: list[DiffItem] = field(default_factory=list)
    memory_snapshot: MemorySnapshot = field(default_factory=MemorySnapshot)
    decision_result: DecisionResult = field(default_factory=DecisionResult)

    need_rag: bool = False
    need_repair_validation: bool = False
    feedback_level: int = 1
    retry_count: int = 0
    max_retry_count: int = 2

    retrieved_knowledge: list[str] = field(default_factory=list)
    repair_candidate: str = ""
    repair_rationale: str = ""

    tool_trace: list[ToolResult] = field(default_factory=list)
    final_response: dict[str, Any] = field(default_factory=dict)

    def record_tool(self, result: ToolResult):
        self.tool_trace.append(result)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "task_id": self.task_id,
            "session_id": self.session_id,
            "project_name": self.project_name,
            "evaluation_result": self.evaluation_result.to_dict(),
            "diff_report": self.diff_report.to_dict(),
            "memory_snapshot": self.memory_snapshot.to_dict(),
            "decision_result": self.decision_result.to_dict(),
            "need_rag": self.need_rag,
            "need_repair_validation": self.need_repair_validation,
            "feedback_level": self.feedback_level,
            "retry_count": self.retry_count,
            "tool_trace": [t.to_dict() for t in self.tool_trace],
        }


@dataclass
class AgentFinalResponse:
    """
    Agent 最终响应（§11.9 AgentFinalResponse JSON Schema）

    上层系统（API / 前端）通过此结构消费 Agent 结果。
    """
    status: str = "done"
    decision: str = "feedback"
    primary_error_type: str = ""
    feedback_level: int = 1
    highlight_node_ids: list[str] = field(default_factory=list)
    student_feedback: str = ""
    need_rag: bool = False
    need_repair_validation: bool = False
    clarification_question: str = ""
    evaluation_summary: dict[str, Any] = field(default_factory=dict)
    diff_summary: str = ""
    tool_trace: list[dict[str, Any]] = field(default_factory=list)
    score: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "decision": self.decision,
            "primary_error_type": self.primary_error_type,
            "feedback_level": self.feedback_level,
            "highlight_node_ids": self.highlight_node_ids,
            "student_feedback": self.student_feedback,
            "need_rag": self.need_rag,
            "need_repair_validation": self.need_repair_validation,
            "clarification_question": self.clarification_question,
            "evaluation_summary": self.evaluation_summary,
            "diff_summary": self.diff_summary,
            "tool_trace": self.tool_trace,
            "score": self.score,
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    @staticmethod
    def json_schema() -> dict[str, Any]:
        """返回 AgentFinalResponse 的 JSON Schema（§11.9）"""
        return {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "title": "AgentFinalResponse",
            "type": "object",
            "required": [
                "status", "decision", "primary_error_type",
                "feedback_level", "highlight_node_ids",
                "student_feedback", "need_rag", "need_repair_validation",
            ],
            "properties": {
                "status": {
                    "type": "string",
                    "enum": ["done", "need_clarification", "failed"],
                },
                "decision": {
                    "type": "string",
                    "enum": [
                        "pass", "feedback", "clarification",
                        "retrieve", "repair_validate",
                    ],
                },
                "primary_error_type": {"type": "string"},
                "feedback_level": {
                    "type": "integer", "minimum": 1, "maximum": 3,
                },
                "highlight_node_ids": {
                    "type": "array", "items": {"type": "string"},
                },
                "student_feedback": {"type": "string"},
                "need_rag": {"type": "boolean"},
                "need_repair_validation": {"type": "boolean"},
                "clarification_question": {"type": "string"},
                "evaluation_summary": {"type": "object"},
                "diff_summary": {"type": "string"},
            },
        }
