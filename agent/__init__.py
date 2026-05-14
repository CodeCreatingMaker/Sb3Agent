"""
AgentT 评测与智能辅导模块

包含：
- gs_parser: GoboScript AST 解析器
- diff_analyzer: AST 差异分析器（语义等价感知）
- auto_evaluator: 自动评测器（Docker 沙盒执行）
- report: 结构化评测报告模型 + Agent 核心数据结构
- practice_agent: PracticeAgent 流程编排（节点式架构）
- llm_tools: LLM 工具调用（针对性修复）
- config: 全局配置

数据结构对齐 agent设计初案2 文档 §3-§6 / §11。
"""

__version__ = "0.3.0"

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
from .practice_agent import (
    PracticeAgent,
    load_context,
    check_completeness,
    run_evaluation,
    run_diff_analysis,
    classify_problem,
    generate_feedback,
    update_memory,
)
from .code_generator import CodeGeneratorPipeline, PipelineResult

__all__ = [
    "AgentFinalResponse",
    "AgentState",
    "AgentStatus",
    "CodeGeneratorPipeline",
    "DecisionResult",
    "DiffItem",
    "DiffReportData",
    "ErrorType",
    "EvaluationReport",
    "EvaluationResultData",
    "MemorySnapshot",
    "PipelineResult",
    "PracticeAgent",
    "Severity",
    "ToolName",
    "ToolResult",
    "check_completeness",
    "classify_problem",
    "generate_feedback",
    "load_context",
    "run_diff_analysis",
    "run_evaluation",
    "update_memory",
]
