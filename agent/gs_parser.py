"""
GoboScript AST 解析器

将 .gs 源代码解析为抽象语法树，供差异分析器和评测器使用。
支持的语法结构：事件块、控制流、语句、表达式、变量声明、过程定义等。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any


class NodeType(Enum):
    PROGRAM = auto()
    EVENT = auto()          # onflag, onkey, onclick, onclone, on "broadcast"
    PROC_DEF = auto()       # proc name(args) { ... }
    BLOCK = auto()          # { ... }
    STATEMENT = auto()      # func arg1, arg2;
    VAR_DECL = auto()       # var x = 0;
    ASSIGNMENT = auto()     # x = expr;  x += expr;
    IF = auto()             # if cond { } elif cond { } else { }
    REPEAT = auto()         # repeat N { }
    FOREVER = auto()        # forever { }
    UNTIL = auto()          # until cond { }
    EXPRESSION = auto()     # 二元/一元表达式
    CALL = auto()           # func(args)
    LITERAL = auto()        # 数字、字符串
    IDENTIFIER = auto()     # 变量名
    PARAM = auto()          # $param
    LIST_ACCESS = auto()    # list[index]
    PROPERTY = auto()       # costumes, sounds 声明
    COMMENT = auto()        # # 注释


@dataclass
class ASTNode:
    type: NodeType
    value: str = ""
    children: list[ASTNode] = field(default_factory=list)
    props: dict[str, Any] = field(default_factory=dict)
    node_id: str = ""
    line: int = 0
    col: int = 0

    def __repr__(self):
        kids = f", children={len(self.children)}" if self.children else ""
        return f"ASTNode({self.type.name}, {self.value!r}{kids})"


# ─── Tokenizer ───

class TokenType(Enum):
    KEYWORD = auto()
    IDENT = auto()
    NUMBER = auto()
    STRING = auto()
    OPERATOR = auto()
    PUNCT = auto()
    PARAM = auto()       # $name
    COMMENT = auto()
    EOF = auto()


@dataclass
class Token:
    type: TokenType
    value: str
    line: int = 0
    col: int = 0


KEYWORDS = {
    "onflag", "onkey", "onclick", "onclone", "on",
    "proc", "if", "elif", "else", "repeat", "forever", "until",
    "var", "not", "and", "or", "true", "false",
    "costumes", "sounds", "as",
}

OPERATORS = {"==", "!=", "<=", ">=", "<", ">", "+", "-", "*", "/", "%", "&", "=", "+=", "-=", "*=", "/="}

_TOKEN_PATTERN = re.compile(
    r"""
    (?P<comment>\#[^\n]*)                     |
    (?P<string>"(?:\\.|[^"\\])*")             |
    (?P<param>\$[A-Za-z_][A-Za-z0-9_]*)      |
    (?P<number>0[xX][0-9a-fA-F]+|0[oO][0-7]+|0[bB][01]+|-?\d+(?:\.\d+)?) |
    (?P<ident>[A-Za-z_][A-Za-z0-9_]*)        |
    (?P<op>[+\-*/%&]=|[!=<>]=|[+\-*/%<>&=]) |
    (?P<punct>[{}()\[\];,])                   |
    (?P<ws>\s+)
    """,
    re.VERBOSE,
)


def tokenize(source: str) -> list[Token]:
    tokens: list[Token] = []
    line, col = 1, 0
    for m in _TOKEN_PATTERN.finditer(source):
        start = m.start()
        text_before = source[col:start] if start > col else ""
        line += text_before.count("\n")

        kind = m.lastgroup
        val = m.group()

        if kind == "ws":
            line += val.count("\n")
            col = m.end()
            continue
        if kind == "comment":
            tokens.append(Token(TokenType.COMMENT, val.lstrip("#").strip(), line, m.start()))
            col = m.end()
            continue

        tok_line = line
        if kind == "string":
            tokens.append(Token(TokenType.STRING, val, tok_line, m.start()))
        elif kind == "param":
            tokens.append(Token(TokenType.PARAM, val, tok_line, m.start()))
        elif kind == "number":
            tokens.append(Token(TokenType.NUMBER, val, tok_line, m.start()))
        elif kind == "ident":
            tt = TokenType.KEYWORD if val in KEYWORDS else TokenType.IDENT
            tokens.append(Token(tt, val, tok_line, m.start()))
        elif kind == "op":
            tokens.append(Token(TokenType.OPERATOR, val, tok_line, m.start()))
        elif kind == "punct":
            tokens.append(Token(TokenType.PUNCT, val, tok_line, m.start()))

        col = m.end()

    tokens.append(Token(TokenType.EOF, "", line, col))
    return tokens


# ─── Parser ───

class ParseError(Exception):
    def __init__(self, message: str, line: int = 0, col: int = 0):
        self.line = line
        self.col = col
        super().__init__(f"line {line}: {message}")


class Parser:
    """递归下降解析器，将 Token 流转换为 AST"""

    def __init__(self, tokens: list[Token], source_name: str = ""):
        self.tokens = tokens
        self.pos = 0
        self.source_name = source_name
        self._node_counter = 0

    def _next_id(self) -> str:
        self._node_counter += 1
        prefix = self.source_name.replace(".gs", "") if self.source_name else "n"
        return f"{prefix}_{self._node_counter}"

    def _cur(self) -> Token:
        return self.tokens[min(self.pos, len(self.tokens) - 1)]

    def _peek(self, offset: int = 0) -> Token:
        idx = min(self.pos + offset, len(self.tokens) - 1)
        return self.tokens[idx]

    def _advance(self) -> Token:
        tok = self._cur()
        if self.pos < len(self.tokens) - 1:
            self.pos += 1
        return tok

    def _expect(self, ttype: TokenType, value: str | None = None) -> Token:
        tok = self._cur()
        if tok.type != ttype or (value is not None and tok.value != value):
            expected = f"{ttype.name}({value})" if value else ttype.name
            raise ParseError(f"expected {expected}, got {tok.type.name}({tok.value!r})", tok.line, tok.col)
        return self._advance()

    def _match(self, ttype: TokenType, value: str | None = None) -> Token | None:
        tok = self._cur()
        if tok.type == ttype and (value is None or tok.value == value):
            return self._advance()
        return None

    def _at_end(self) -> bool:
        return self._cur().type == TokenType.EOF

    def parse(self) -> ASTNode:
        program = ASTNode(NodeType.PROGRAM, self.source_name, node_id=self._next_id())
        while not self._at_end():
            node = self._parse_top_level()
            if node:
                program.children.append(node)
        return program

    def _parse_top_level(self) -> ASTNode | None:
        tok = self._cur()

        if tok.type == TokenType.COMMENT:
            self._advance()
            return ASTNode(NodeType.COMMENT, tok.value, node_id=self._next_id(), line=tok.line)

        if tok.type == TokenType.KEYWORD:
            if tok.value == "onflag":
                return self._parse_event("onflag")
            if tok.value == "onkey":
                return self._parse_event_with_arg("onkey")
            if tok.value == "onclick":
                return self._parse_event("onclick")
            if tok.value == "onclone":
                return self._parse_event("onclone")
            if tok.value == "on":
                return self._parse_event_with_arg("on")
            if tok.value == "proc":
                return self._parse_proc_def()
            if tok.value == "var":
                return self._parse_var_decl()
            if tok.value == "costumes":
                return self._parse_property("costumes")
            if tok.value == "sounds":
                return self._parse_property("sounds")
            if tok.value in ("if", "repeat", "forever", "until"):
                return self._parse_control(tok.value)

        if tok.type == TokenType.IDENT:
            return self._parse_statement_or_assignment()

        self._advance()
        return None

    def _parse_event(self, event_type: str) -> ASTNode:
        tok = self._advance()
        node = ASTNode(NodeType.EVENT, event_type, node_id=self._next_id(), line=tok.line)
        if self._match(TokenType.PUNCT, "{"):
            node.children = self._parse_block_body()
        return node

    def _parse_event_with_arg(self, event_type: str) -> ASTNode:
        tok = self._advance()
        node = ASTNode(NodeType.EVENT, event_type, node_id=self._next_id(), line=tok.line)
        arg_tok = self._cur()
        if arg_tok.type == TokenType.STRING:
            node.props["arg"] = self._advance().value.strip('"')
        elif arg_tok.type == TokenType.IDENT:
            node.props["arg"] = self._advance().value
        if self._match(TokenType.PUNCT, "{"):
            node.children = self._parse_block_body()
        return node

    def _parse_proc_def(self) -> ASTNode:
        tok = self._advance()
        name_tok = self._expect(TokenType.IDENT)
        node = ASTNode(NodeType.PROC_DEF, name_tok.value, node_id=self._next_id(), line=tok.line)
        params: list[str] = []
        while not self._at_end() and not (self._cur().type == TokenType.PUNCT and self._cur().value == "{"):
            ptok = self._advance()
            if ptok.type == TokenType.PARAM:
                params.append(ptok.value)
            elif ptok.type == TokenType.IDENT:
                params.append(ptok.value)
        node.props["params"] = params
        if self._match(TokenType.PUNCT, "{"):
            node.children = self._parse_block_body()
        return node

    def _parse_block_body(self) -> list[ASTNode]:
        stmts: list[ASTNode] = []
        while not self._at_end() and not (self._cur().type == TokenType.PUNCT and self._cur().value == "}"):
            s = self._parse_inner_statement()
            if s:
                stmts.append(s)
        self._match(TokenType.PUNCT, "}")
        return stmts

    def _parse_inner_statement(self) -> ASTNode | None:
        tok = self._cur()

        if tok.type == TokenType.COMMENT:
            self._advance()
            return ASTNode(NodeType.COMMENT, tok.value, node_id=self._next_id(), line=tok.line)

        if tok.type == TokenType.KEYWORD:
            if tok.value in ("if", "repeat", "forever", "until"):
                return self._parse_control(tok.value)
            if tok.value == "var":
                return self._parse_var_decl()

        if tok.type in (TokenType.IDENT, TokenType.KEYWORD):
            return self._parse_statement_or_assignment()

        self._advance()
        return None

    def _parse_control(self, keyword: str) -> ASTNode:
        tok = self._advance()

        if keyword == "forever":
            node = ASTNode(NodeType.FOREVER, "forever", node_id=self._next_id(), line=tok.line)
            if self._match(TokenType.PUNCT, "{"):
                node.children = self._parse_block_body()
            return node

        if keyword == "repeat":
            node = ASTNode(NodeType.REPEAT, "repeat", node_id=self._next_id(), line=tok.line)
            node.props["count"] = self._parse_expression_until("{")
            if self._match(TokenType.PUNCT, "{"):
                node.children = self._parse_block_body()
            return node

        if keyword == "until":
            node = ASTNode(NodeType.UNTIL, "until", node_id=self._next_id(), line=tok.line)
            node.props["condition"] = self._parse_expression_until("{")
            if self._match(TokenType.PUNCT, "{"):
                node.children = self._parse_block_body()
            return node

        if keyword == "if":
            return self._parse_if()

        self._advance()
        return ASTNode(NodeType.STATEMENT, keyword, node_id=self._next_id(), line=tok.line)

    def _parse_if(self) -> ASTNode:
        tok = self._cur()
        node = ASTNode(NodeType.IF, "if", node_id=self._next_id(), line=tok.line)
        node.props["condition"] = self._parse_expression_until("{")
        if self._match(TokenType.PUNCT, "{"):
            node.children = self._parse_block_body()

        branches: list[ASTNode] = []
        while self._match(TokenType.KEYWORD, "elif"):
            elif_node = ASTNode(NodeType.IF, "elif", node_id=self._next_id(), line=self._cur().line)
            elif_node.props["condition"] = self._parse_expression_until("{")
            if self._match(TokenType.PUNCT, "{"):
                elif_node.children = self._parse_block_body()
            branches.append(elif_node)

        if self._match(TokenType.KEYWORD, "else"):
            else_node = ASTNode(NodeType.IF, "else", node_id=self._next_id(), line=self._cur().line)
            if self._match(TokenType.PUNCT, "{"):
                else_node.children = self._parse_block_body()
            branches.append(else_node)

        if branches:
            node.props["branches"] = branches
        return node

    def _parse_var_decl(self) -> ASTNode:
        tok = self._advance()
        name_tok = self._expect(TokenType.IDENT)
        node = ASTNode(NodeType.VAR_DECL, name_tok.value, node_id=self._next_id(), line=tok.line)
        if self._match(TokenType.OPERATOR, "="):
            node.props["init"] = self._parse_expression_until(";")
        self._match(TokenType.PUNCT, ";")
        return node

    def _parse_statement_or_assignment(self) -> ASTNode:
        tok = self._cur()
        name_tok = self._advance()

        if self._cur().type == TokenType.OPERATOR and self._cur().value in ("=", "+=", "-=", "*=", "/="):
            op = self._advance()
            node = ASTNode(NodeType.ASSIGNMENT, name_tok.value, node_id=self._next_id(), line=tok.line)
            node.props["operator"] = op.value
            node.props["value"] = self._parse_expression_until(";")
            self._match(TokenType.PUNCT, ";")
            return node

        if self._cur().type == TokenType.PUNCT and self._cur().value == "[":
            self._advance()
            index_expr = self._parse_expression_until("]")
            self._match(TokenType.PUNCT, "]")
            if self._cur().type == TokenType.OPERATOR and self._cur().value in ("=", "+="):
                op = self._advance()
                node = ASTNode(NodeType.ASSIGNMENT, name_tok.value, node_id=self._next_id(), line=tok.line)
                node.props["operator"] = op.value
                node.props["index"] = index_expr
                node.props["value"] = self._parse_expression_until(";")
                self._match(TokenType.PUNCT, ";")
                return node

        node = ASTNode(NodeType.STATEMENT, name_tok.value, node_id=self._next_id(), line=tok.line)
        args = self._collect_args_until(";")
        node.props["args"] = args
        self._match(TokenType.PUNCT, ";")
        return node

    def _parse_property(self, prop_type: str) -> ASTNode:
        tok = self._advance()
        node = ASTNode(NodeType.PROPERTY, prop_type, node_id=self._next_id(), line=tok.line)
        items: list[dict[str, str]] = []
        while not self._at_end() and not (self._cur().type == TokenType.PUNCT and self._cur().value == ";"):
            path_tok = self._cur()
            if path_tok.type == TokenType.STRING:
                path = self._advance().value.strip('"')
                alias = ""
                if self._match(TokenType.KEYWORD, "as"):
                    alias_tok = self._cur()
                    if alias_tok.type == TokenType.STRING:
                        alias = self._advance().value.strip('"')
                items.append({"path": path, "alias": alias})
            else:
                self._advance()
            self._match(TokenType.PUNCT, ",")
        self._match(TokenType.PUNCT, ";")
        node.props["items"] = items
        return node

    def _parse_expression_until(self, stop: str) -> ASTNode:
        parts: list[str] = []
        start_tok = self._cur()
        depth = 0
        while not self._at_end():
            cur = self._cur()
            if cur.type == TokenType.PUNCT and cur.value == stop and depth == 0:
                break
            if cur.type == TokenType.PUNCT and cur.value in ("(", "["):
                depth += 1
            if cur.type == TokenType.PUNCT and cur.value in (")", "]"):
                depth -= 1
            parts.append(cur.value)
            self._advance()
        expr_str = " ".join(parts)
        return ASTNode(NodeType.EXPRESSION, expr_str, node_id=self._next_id(), line=start_tok.line)

    def _collect_args_until(self, stop: str) -> list[str]:
        args: list[str] = []
        depth = 0
        current: list[str] = []
        while not self._at_end():
            cur = self._cur()
            if cur.type == TokenType.PUNCT and cur.value == stop and depth == 0:
                break
            if cur.type == TokenType.PUNCT and cur.value in ("(", "[", "{"):
                depth += 1
            if cur.type == TokenType.PUNCT and cur.value in (")", "]", "}"):
                depth -= 1
            if cur.type == TokenType.PUNCT and cur.value == "," and depth == 0:
                if current:
                    args.append(" ".join(current))
                    current = []
                self._advance()
                continue
            current.append(cur.value)
            self._advance()
        if current:
            args.append(" ".join(current))
        return args


def parse_gs(source: str, filename: str = "") -> ASTNode:
    """解析 GoboScript 源代码，返回 AST 根节点"""
    tokens = tokenize(source)
    parser = Parser(tokens, filename)
    return parser.parse()


def parse_gs_file(path: str | Path) -> ASTNode:
    """解析 .gs 文件，返回 AST 根节点"""
    from pathlib import Path as P
    p = P(path)
    source = p.read_text(encoding="utf-8")
    return parse_gs(source, p.name)
