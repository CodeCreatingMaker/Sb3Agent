"""
AST 差异分析器

比对学生代码 AST 与标准答案 AST，支持：
- 语义等价识别（交换律、顺序无关的并列逻辑）
- 结构化差异报告输出（含节点 ID 供前端高亮）
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .gs_parser import ASTNode, NodeType, parse_gs, parse_gs_file
from .report import DiffItem, ErrorType, Severity


# ─── 语义等价规则 ───

COMMUTATIVE_OPS = {"+", "*", "==", "!=", "and", "or", "&"}

ORDER_INDEPENDENT_STMTS = {
    "set_x", "set_y", "set_size", "set_rotation_style_all_around",
    "set_rotation_style_left_right", "set_rotation_style_do_not_rotate",
    "show", "hide", "set_pen_color", "set_pen_size",
    "pen_up", "pen_down", "erase_all",
}


def normalize_number(val: str) -> float | None:
    """将各种数字格式统一为 float 进行比较"""
    try:
        val = val.strip()
        if val.startswith("0x") or val.startswith("0X"):
            return float(int(val, 16))
        if val.startswith("0o") or val.startswith("0O"):
            return float(int(val, 8))
        if val.startswith("0b") or val.startswith("0B"):
            return float(int(val, 2))
        return float(val)
    except (ValueError, TypeError):
        return None


def normalize_expr(expr: str) -> str:
    """标准化表达式字符串，去除多余空格"""
    return re.sub(r"\s+", " ", expr.strip())


def is_commutative_expr(expr: str) -> tuple[bool, str, str, str]:
    """检查表达式是否包含可交换运算符，返回 (是否可交换, 左操作数, 运算符, 右操作数)"""
    for op in COMMUTATIVE_OPS:
        sep = f" {op} " if len(op) > 1 else f" {op} "
        if sep in expr:
            parts = expr.split(sep, 1)
            if len(parts) == 2:
                return True, parts[0].strip(), op, parts[1].strip()
    return False, "", "", ""


def exprs_semantically_equal(expr_a: str, expr_b: str) -> bool:
    """判断两个表达式是否语义等价"""
    a = normalize_expr(expr_a)
    b = normalize_expr(expr_b)

    if a == b:
        return True

    num_a = normalize_number(a)
    num_b = normalize_number(b)
    if num_a is not None and num_b is not None and num_a == num_b:
        return True

    is_comm_a, left_a, op_a, right_a = is_commutative_expr(a)
    is_comm_b, left_b, op_b, right_b = is_commutative_expr(b)
    if is_comm_a and is_comm_b and op_a == op_b:
        if (exprs_semantically_equal(left_a, left_b) and exprs_semantically_equal(right_a, right_b)):
            return True
        if (exprs_semantically_equal(left_a, right_b) and exprs_semantically_equal(right_a, left_b)):
            return True

    return False


# ─── AST 节点比对 ───

def _match_nodes_by_signature(
    expected: list[ASTNode], actual: list[ASTNode]
) -> list[tuple[ASTNode | None, ASTNode | None]]:
    """将两组节点按签名配对，未匹配的标记为 None"""
    def sig(n: ASTNode) -> str:
        return f"{n.type.name}:{n.value}"

    used_actual: set[int] = set()
    pairs: list[tuple[ASTNode | None, ASTNode | None]] = []

    for exp_node in expected:
        exp_sig = sig(exp_node)
        matched = False
        for i, act_node in enumerate(actual):
            if i not in used_actual and sig(act_node) == exp_sig:
                pairs.append((exp_node, act_node))
                used_actual.add(i)
                matched = True
                break
        if not matched:
            pairs.append((exp_node, None))

    for i, act_node in enumerate(actual):
        if i not in used_actual:
            pairs.append((None, act_node))

    return pairs


def diff_nodes(
    expected: ASTNode,
    actual: ASTNode,
    file: str = "",
    diffs: list[DiffItem] | None = None,
) -> list[DiffItem]:
    """递归比对两棵 AST，返回差异列表"""
    if diffs is None:
        diffs = []

    if expected.type != actual.type:
        diffs.append(DiffItem(
            error_type=ErrorType.WRONG_STRUCTURE,
            severity=Severity.ERROR,
            node_id=actual.node_id or expected.node_id,
            description=f"结构类型不匹配: 期望 {expected.type.name}，实际 {actual.type.name}",
            expected=expected.type.name,
            actual=actual.type.name,
            file=file,
            line=actual.line,
            suggestion=f"应使用 {expected.value} 结构",
        ))
        return diffs

    if expected.type == NodeType.EVENT:
        if expected.value != actual.value:
            diffs.append(DiffItem(
                error_type=ErrorType.WRONG_EVENT,
                severity=Severity.ERROR,
                node_id=actual.node_id,
                description=f"事件类型错误: 期望 {expected.value}，实际 {actual.value}",
                expected=expected.value,
                actual=actual.value,
                file=file,
                line=actual.line,
            ))
        exp_arg = expected.props.get("arg", "")
        act_arg = actual.props.get("arg", "")
        if exp_arg and exp_arg != act_arg:
            diffs.append(DiffItem(
                error_type=ErrorType.WRONG_VALUE,
                severity=Severity.ERROR,
                node_id=actual.node_id,
                description=f"事件参数错误: 期望 {exp_arg!r}，实际 {act_arg!r}",
                expected=exp_arg,
                actual=act_arg,
                file=file,
                line=actual.line,
            ))

    if expected.type == NodeType.STATEMENT:
        if expected.value != actual.value:
            diffs.append(DiffItem(
                error_type=ErrorType.WRONG_VALUE,
                severity=Severity.ERROR,
                node_id=actual.node_id,
                description=f"语句名称错误: 期望 {expected.value}，实际 {actual.value}",
                expected=expected.value,
                actual=actual.value,
                file=file,
                line=actual.line,
            ))
        else:
            _diff_args(expected, actual, file, diffs)

    if expected.type == NodeType.ASSIGNMENT:
        if expected.value != actual.value:
            diffs.append(DiffItem(
                error_type=ErrorType.WRONG_VALUE,
                severity=Severity.ERROR,
                node_id=actual.node_id,
                description=f"赋值目标错误: 期望 {expected.value}，实际 {actual.value}",
                expected=expected.value,
                actual=actual.value,
                file=file,
                line=actual.line,
            ))
        exp_op = expected.props.get("operator", "=")
        act_op = actual.props.get("operator", "=")
        if exp_op != act_op:
            diffs.append(DiffItem(
                error_type=ErrorType.WRONG_OPERATOR,
                severity=Severity.ERROR,
                node_id=actual.node_id,
                description=f"赋值运算符错误: 期望 {exp_op}，实际 {act_op}",
                expected=exp_op,
                actual=act_op,
                file=file,
                line=actual.line,
            ))
        _diff_expression_prop(expected, actual, "value", file, diffs)

    if expected.type == NodeType.VAR_DECL:
        if expected.value != actual.value:
            diffs.append(DiffItem(
                error_type=ErrorType.MISSING_VARIABLE,
                severity=Severity.ERROR,
                node_id=actual.node_id,
                description=f"变量名错误: 期望 {expected.value}，实际 {actual.value}",
                expected=expected.value,
                actual=actual.value,
                file=file,
                line=actual.line,
            ))
        _diff_expression_prop(expected, actual, "init", file, diffs)

    if expected.type in (NodeType.IF, NodeType.UNTIL, NodeType.REPEAT):
        _diff_expression_prop(expected, actual, "condition", file, diffs)
        _diff_expression_prop(expected, actual, "count", file, diffs)

    if expected.type == NodeType.EXPRESSION:
        if not exprs_semantically_equal(expected.value, actual.value):
            diffs.append(DiffItem(
                error_type=ErrorType.WRONG_VALUE,
                severity=Severity.WARNING,
                node_id=actual.node_id,
                description=f"表达式差异: 期望 {expected.value!r}，实际 {actual.value!r}",
                expected=expected.value,
                actual=actual.value,
                file=file,
                line=actual.line,
            ))

    _diff_children(expected, actual, file, diffs)

    return diffs


def _diff_args(expected: ASTNode, actual: ASTNode, file: str, diffs: list[DiffItem]):
    exp_args = expected.props.get("args", [])
    act_args = actual.props.get("args", [])
    for i, (ea, aa) in enumerate(zip(exp_args, act_args)):
        if not exprs_semantically_equal(ea, aa):
            diffs.append(DiffItem(
                error_type=ErrorType.WRONG_VALUE,
                severity=Severity.ERROR,
                node_id=actual.node_id,
                description=f"{actual.value} 第{i+1}个参数错误: 期望 {ea!r}，实际 {aa!r}",
                expected=ea,
                actual=aa,
                file=file,
                line=actual.line,
            ))
    if len(exp_args) != len(act_args):
        diffs.append(DiffItem(
            error_type=ErrorType.WRONG_VALUE,
            severity=Severity.WARNING,
            node_id=actual.node_id,
            description=f"{actual.value} 参数数量不匹配: 期望 {len(exp_args)}，实际 {len(act_args)}",
            expected=str(len(exp_args)),
            actual=str(len(act_args)),
            file=file,
            line=actual.line,
        ))


def _diff_expression_prop(
    expected: ASTNode, actual: ASTNode, prop: str, file: str, diffs: list[DiffItem]
):
    exp_expr = expected.props.get(prop)
    act_expr = actual.props.get(prop)
    if exp_expr and act_expr:
        if isinstance(exp_expr, ASTNode) and isinstance(act_expr, ASTNode):
            diff_nodes(exp_expr, act_expr, file, diffs)
        elif isinstance(exp_expr, str) and isinstance(act_expr, str):
            if not exprs_semantically_equal(exp_expr, act_expr):
                diffs.append(DiffItem(
                    error_type=ErrorType.WRONG_VALUE,
                    severity=Severity.ERROR,
                    node_id=actual.node_id,
                    description=f"{prop} 表达式差异",
                    expected=str(exp_expr),
                    actual=str(act_expr),
                    file=file,
                    line=actual.line,
                ))
    elif exp_expr and not act_expr:
        diffs.append(DiffItem(
            error_type=ErrorType.MISSING_BLOCK,
            severity=Severity.ERROR,
            node_id=expected.node_id,
            description=f"缺少 {prop} 表达式",
            expected=str(exp_expr),
            file=file,
            line=expected.line,
        ))


def _diff_children(
    expected: ASTNode, actual: ASTNode, file: str, diffs: list[DiffItem]
):
    exp_kids = [c for c in expected.children if c.type != NodeType.COMMENT]
    act_kids = [c for c in actual.children if c.type != NodeType.COMMENT]

    can_reorder = all(
        c.type == NodeType.STATEMENT and c.value in ORDER_INDEPENDENT_STMTS
        for c in exp_kids
    )

    if can_reorder:
        pairs = _match_nodes_by_signature(exp_kids, act_kids)
    else:
        pairs = list(zip(
            exp_kids + [None] * max(0, len(act_kids) - len(exp_kids)),
            act_kids + [None] * max(0, len(exp_kids) - len(act_kids)),
        ))

    for exp_child, act_child in pairs:
        if exp_child and act_child:
            diff_nodes(exp_child, act_child, file, diffs)
        elif exp_child and not act_child:
            diffs.append(DiffItem(
                error_type=ErrorType.MISSING_BLOCK,
                severity=Severity.ERROR,
                node_id=exp_child.node_id,
                description=f"缺少 {exp_child.type.name}: {exp_child.value}",
                expected=exp_child.value,
                file=file,
                line=exp_child.line,
                suggestion=f"需要添加 {exp_child.value} 语句",
            ))
        elif act_child and not exp_child:
            diffs.append(DiffItem(
                error_type=ErrorType.EXTRA_BLOCK,
                severity=Severity.WARNING,
                node_id=act_child.node_id,
                description=f"多余的 {act_child.type.name}: {act_child.value}",
                actual=act_child.value,
                file=file,
                line=act_child.line,
            ))


# ─── 高层 API ───

def diff_gs_source(
    expected_source: str,
    actual_source: str,
    filename: str = "",
) -> list[DiffItem]:
    """比对两段 GoboScript 源代码，返回差异列表"""
    exp_ast = parse_gs(expected_source, f"expected_{filename}")
    act_ast = parse_gs(actual_source, f"actual_{filename}")
    return diff_nodes(exp_ast, act_ast, filename)


def diff_gs_files(expected_path: str | Path, actual_path: str | Path) -> list[DiffItem]:
    """比对两个 .gs 文件，返回差异列表"""
    exp_ast = parse_gs_file(expected_path)
    act_ast = parse_gs_file(actual_path)
    filename = Path(actual_path).name
    return diff_nodes(exp_ast, act_ast, filename)


def diff_project(
    expected_dir: str | Path,
    actual_dir: str | Path,
) -> list[DiffItem]:
    """比对两个 gs 工程目录下所有 .gs 文件"""
    exp_dir = Path(expected_dir)
    act_dir = Path(actual_dir)
    all_diffs: list[DiffItem] = []

    exp_files = {f.name for f in exp_dir.glob("*.gs")}
    act_files = {f.name for f in act_dir.glob("*.gs")}

    for name in exp_files - act_files:
        all_diffs.append(DiffItem(
            error_type=ErrorType.MISSING_BLOCK,
            severity=Severity.CRITICAL,
            node_id=f"file_{name}",
            description=f"缺少文件: {name}",
            expected=name,
            file=name,
        ))

    for name in act_files - exp_files:
        all_diffs.append(DiffItem(
            error_type=ErrorType.EXTRA_BLOCK,
            severity=Severity.WARNING,
            node_id=f"file_{name}",
            description=f"多余文件: {name}",
            actual=name,
            file=name,
        ))

    for name in exp_files & act_files:
        file_diffs = diff_gs_files(exp_dir / name, act_dir / name)
        all_diffs.extend(file_diffs)

    return all_diffs
