# Agent 模块 — 评测与智能辅导系统

## 概述

本模块是 AgentT 项目第二阶段的核心组件，在现有的 sb3→gs 拆解和 gs→sb3 编译流程基础上，新增了**差异分析器**、**自动评测器**和 **PracticeAgent 流程编排**，实现对学生 Scratch 积木代码的自动评测、错误定位和智能辅导。

## 架构

```
agent/
├── __init__.py          # 模块入口
├── config.py            # 全局配置（模型、Docker、评测参数）
├── gs_parser.py         # GoboScript AST 解析器
├── report.py            # 结构化评测报告模型
├── diff_analyzer.py     # AST 差异分析器（语义等价感知）
├── auto_evaluator.py    # 自动评测器（编译 + Docker 沙盒执行）
├── llm_tools.py         # LLM 工具集（修复、反馈、讲解）
└── practice_agent.py    # PracticeAgent 流程编排
```

## 数据流

```
学生提交 sb3
    │
    ▼
sb2gs（拆解为 gs 工程）
    │
    ▼
┌─────────────────────────────────┐
│         PracticeAgent           │
│                                 │
│  1. auto_evaluator 编译评测     │
│     ├─ 调用 goboscript 编译     │
│     └─ Docker 沙盒执行          │
│                                 │
│  2. diff_analyzer 差异分析      │
│     ├─ AST 解析（gs_parser）    │
│     ├─ 语义等价比对             │
│     └─ 生成结构化报告           │
│                                 │
│  3. 决策树                      │
│     ├─ 通过 → 鼓励 + 写库      │
│     └─ 未通过 → 修复 + 反馈    │
│         ├─ LLM 针对性修复       │
│         ├─ 反复错误 → 知识讲解  │
│         └─ 多轮上下文管理       │
└─────────────────────────────────┘
    │
    ▼
gsTosb3（编译回 sb3）
```

## 各模块说明

### 1. gs_parser.py — AST 解析器

将 GoboScript 源代码解析为抽象语法树（AST），是差异分析和评测的基础。

**支持的语法结构：**
- 事件块：`onflag`、`onkey`、`onclick`、`onclone`、`on "broadcast"`
- 控制流：`if/elif/else`、`repeat`、`forever`、`until`
- 语句：`move`、`goto`、`say` 等所有 GoboScript 内置语句
- 变量：`var x = 0;`、赋值 `x = expr;`、复合赋值 `x += expr;`
- 过程定义：`proc name $param { ... }`
- 表达式：二元运算、函数调用、列表访问
- 资源声明：`costumes`、`sounds`

**使用示例：**
```python
from agent.gs_parser import parse_gs

ast = parse_gs('''
onflag {
    var score = 0;
    forever {
        if key_pressed("space") {
            score += 1;
        }
    }
}
''', filename="stage.gs")
```

### 2. diff_analyzer.py — 差异分析器

比对学生代码 AST 与标准答案 AST，输出结构化差异报告。

**核心能力：**
- **语义等价识别**：`1 + 2` 和 `2 + 1` 被视为等价（交换律）
- **顺序无关比对**：`set_x`、`set_y` 等初始化语句顺序不影响判定
- **数值格式统一**：`0xFF` 和 `255` 被视为等价
- **结构化输出**：每条差异包含错误类型、节点 ID、行号、修复建议

**使用示例：**
```python
from agent.diff_analyzer import diff_gs_source

diffs = diff_gs_source(
    expected_source="onflag { move 10; }",
    actual_source="onflag { move 20; }",
    filename="sprite.gs"
)
for d in diffs:
    print(f"[{d.error_type.name}] {d.description} (节点: {d.node_id})")
```

### 3. auto_evaluator.py — 自动评测器

负责编译和执行评测，支持 Docker 沙盒隔离。

**功能：**
- 调用 goboscript 编译器将 gs 工程编译为 sb3
- 在 Docker 容器中执行生成的脚本（内存限制 128MB、超时 10 秒、禁用网络）
- Docker 不可用时自动回退到本地 Node.js 执行
- 捕获编译错误、运行时异常、超时、内存溢出等状态

**Docker 安全配置：**
- 内存限制：128MB
- CPU 配额：50%
- 进程数限制：50
- 网络：禁用
- 文件系统：只读挂载

### 4. report.py — 评测报告模型

定义了评测系统的所有数据结构。

**错误类型（ErrorType）：**
| 类型 | 说明 |
|------|------|
| MISSING_BLOCK | 缺少积木块 |
| EXTRA_BLOCK | 多余积木块 |
| WRONG_VALUE | 参数值错误 |
| WRONG_ORDER | 顺序错误 |
| WRONG_OPERATOR | 运算符错误 |
| WRONG_CONDITION | 条件表达式错误 |
| WRONG_STRUCTURE | 控制结构错误 |
| COMPILE_ERROR | 编译错误 |
| RUNTIME_ERROR | 运行时错误 |
| TIMEOUT | 执行超时 |

**报告结构：**
```json
{
    "project_name": "CatchGame",
    "passed": false,
    "score": 0.7,
    "diffs": [
        {
            "error_type": "WRONG_VALUE",
            "severity": "error",
            "node_id": "Apple_5",
            "description": "move 第1个参数错误: 期望 '10'，实际 '20'",
            "file": "Apple.gs",
            "line": 8,
            "suggestion": ""
        }
    ]
}
```

### 5. llm_tools.py — LLM 工具集

Agent 可调用的工具函数，用于与 LLM 交互。

| 工具 | 功能 |
|------|------|
| `tool_fix_code` | 根据错误特征调用 LLM 修复指定文件 |
| `tool_generate_feedback` | 生成面向学生的教学反馈 |
| `tool_generate_encouragement` | 生成通关鼓励话术 |
| `tool_explain_concept` | 对反复出错的概念进行讲解 |

### 6. practice_agent.py — PracticeAgent

核心流程编排器，串联所有模块。

**工作流：**
1. 接收学生代码提交
2. 调用 auto_evaluator 进行编译和评测
3. 调用 diff_analyzer 进行 AST 差异分析
4. 决策树判断：
   - **通过** → 生成鼓励 → 记录结果
   - **未通过** → 提取错误特征 → 调用 LLM 修复 → 生成反馈
5. 检测反复错误（频次 ≥ 2）→ 触发知识点讲解
6. 多轮对话上下文管理（分层压缩，限制最大轮数）

**使用示例：**
```python
from pathlib import Path
from agent.practice_agent import PracticeAgent
from agent.config import AgentConfig

config = AgentConfig()
agent = PracticeAgent(config)

response = agent.process_submission(
    student_dir=Path("data/gs_Files/CatchGame"),
    answer_dir=Path("data/gs_Files/CatchGame_answer"),
    session_id="student_001",
)

print(f"通过: {response.report.passed}")
print(f"得分: {response.report.score:.0%}")
print(f"反馈: {response.feedback}")
```

## 配置

通过 `config.py` 中的 `AgentConfig` 进行配置：

```python
from agent.config import AgentConfig, ModelConfig

config = AgentConfig(
    model=ModelConfig(
        api_key="your-api-key",
        model_name="gemini-3.1-pro-preview",
    ),
    max_repair_attempts=6,
    max_conversation_turns=5,
)
```

也可通过环境变量配置：
- `MODEL_API_KEY`：模型 API 密钥
- `MODEL_API_ENDPOINT`：API 端点
- `MODEL_NAME`：模型名称

## 依赖

- Python 3.10+
- requests（LLM API 调用）
- Docker（可选，用于沙盒执行）
- Node.js（可选，Docker 不可用时的回退执行环境）
