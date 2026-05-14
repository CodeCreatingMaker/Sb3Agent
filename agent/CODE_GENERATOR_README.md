# CodeGeneratorPipeline 使用说明

## 概述

`CodeGeneratorPipeline` 将 sb2gs、AIToGs、gsTosb3 三个工具串联为一条自动化流水线：

```
.sb3 文件 → [sb2gs 反编译] → gs 工程 → [AI 代码生成] → gs 工程(含代码) → [goboscript 编译] → .sb3 文件
```

## 环境配置

### 1. Python 环境

本工具依赖两个独立的 Python 环境（通过子进程调用，互不冲突）：

| 环境 | 用途 | Python 版本要求 | 路径 |
|------|------|----------------|------|
| sb2gs_env | 运行 sb2gs 反编译 | >= 3.13 | `D:\AI\anaconda\envs\sb2gs_env\python.exe` |
| gsTosb3 venv | 运行 AIToGs 代码生成 | >= 3.9 | `E:\AI_Project\AgentT\gsTosb3\.venv\Scripts\python.exe` |

#### 创建 sb2gs_env（conda）

```bash
conda create -n sb2gs_env python=3.13 -y
conda activate sb2gs_env
pip install pillow>=11.3.0 rich>=14.0.0 toml>=0.10.2
```

#### 创建 gsTosb3 venv

```bash
cd E:\AI_Project\AgentT\gsTosb3
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt   # 或手动安装 openai/requests 等 AIToGs 依赖
```

### 2. goboscript 编译器

需要 `goboscript.exe` 位于 `E:\AI_Project\AgentT\gsTosb3\goboscript.exe`。

### 3. 环境变量

在项目根目录 `.env` 文件中配置 LLM API 信息：

```env
LLM_API_KEY=your_api_key_here
LLM_MODEL_NAME=your_model_name
LLM_API_ENDPOINT=https://your-api-endpoint/v1
```

### 4. 目录结构要求

```
AgentT/
├── agent/
│   ├── code_generator.py    # 流水线主模块
│   ├── config.py            # 配置
│   ├── llm_tools.py         # LLM 调用工具（修复时使用）
│   └── __init__.py
├── data/
│   ├── sb3_Files/           # 所有输入 .sb3 文件存放处
│   └── gs_Files/            # 所有 gs 工程存放处
├── output/                  # 所有生成的 .sb3 文件输出目录
├── sb2gs/
│   └── src/sb2gs/           # sb2gs 源码
├── gsTosb3/
│   ├── AIToGs/
│   │   └── fetch_from_model_v2.py  # AI 代码生成脚本
│   ├── language/            # GoboScript 语法文档（修复时参考）
│   ├── goboscript.exe       # 编译器
│   └── .venv/               # gsTosb3 虚拟环境
└── .env
```

---

## Agent 调用接口

### 导入

```python
from agent import CodeGeneratorPipeline, PipelineResult
from pathlib import Path
```

### 初始化

```python
# 使用默认配置（自动从 .env 和项目结构中读取）
pipeline = CodeGeneratorPipeline()

# 或传入自定义配置
from agent.config import AgentConfig, ModelConfig
config = AgentConfig(
    model=ModelConfig(
        api_key="sk-xxx",
        model_name="your-model",
        api_endpoint="https://your-endpoint/v1",
    )
)
pipeline = CodeGeneratorPipeline(config)
```

### 方法一：`run()` — 基础流水线

```python
result = pipeline.run(
    input_sb3=Path("path/to/input.sb3"),   # 必填：输入 .sb3 文件
    output_sb3=Path("path/to/output.sb3"), # 可选：输出路径，默认 output/{stem}_generated.sb3
    work_dir=Path("path/to/workspace"),    # 可选：中间 gs 工程目录，默认临时目录
    keep_work_dir=False,                   # 可选：是否保留中间目录，默认 False
)
```

### 方法二：`run_with_repair()` — 带自动修复的流水线

编译失败时自动调用 LLM 分析错误并修复 .gs 文件，然后重新编译。

```python
result = pipeline.run_with_repair(
    input_sb3=Path("path/to/input.sb3"),   # 必填：输入 .sb3 文件
    output_sb3=Path("path/to/output.sb3"), # 可选：输出路径
    work_dir=Path("path/to/workspace"),    # 可选：中间工程目录
    keep_work_dir=False,                   # 可选：是否保留中间目录
    max_retries=3,                         # 可选：最大修复重试次数，默认 3
)
```

---

## 返回值：PipelineResult

```python
@dataclass
class PipelineResult:
    success: bool              # 流水线是否成功完成
    output_sb3: Path | None    # 输出 .sb3 文件路径
    gs_project_dir: Path | None # 中间 gs 工程目录路径
    generated_files: list[str] # AI 生成的 .gs 文件列表
    compile_stdout: str        # goboscript 编译标准输出
    compile_stderr: str        # goboscript 编译错误输出
    error_message: str         # 失败时的错误信息
    duration_ms: int           # 总耗时（毫秒）
```

### 序列化

```python
result.to_dict()  # 返回 dict，所有 Path 转为 str，可直接 json.dumps
```

---

## 完整调用示例

```python
from agent import CodeGeneratorPipeline
from pathlib import Path

pipeline = CodeGeneratorPipeline()

# 执行代码生成
result = pipeline.run_with_repair(
    input_sb3=Path(r"E:\AI_Project\AgentT\data\sb3_Files\my_scratch_project.sb3"),
    max_retries=3,
)

if result.success:
    print(f"生成成功: {result.output_sb3}")
    print(f"生成文件: {result.generated_files}")
    print(f"耗时: {result.duration_ms}ms")
else:
    print(f"生成失败: {result.error_message}")
    if result.compile_stderr:
        print(f"编译错误: {result.compile_stderr[:500]}")
```

---

## 参数速查表

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `input_sb3` | `Path` | 是 | — | 输入的 .sb3 文件路径（建议放在 `data/sb3_Files/`） |
| `output_sb3` | `Path \| None` | 否 | `output/{input_stem}_generated.sb3` | 输出 .sb3 文件路径 |
| `work_dir` | `Path \| None` | 否 | 系统临时目录 | 中间 gs 工程存放目录 |
| `keep_work_dir` | `bool` | 否 | `False` | 是否保留中间工程目录 |
| `max_retries` | `int` | 否 | `3` | 编译失败时最大修复重试次数（仅 `run_with_repair`） |

---

## 错误处理

流水线不会抛出异常，所有错误通过 `PipelineResult.error_message` 返回：

| 错误场景 | error_message 示例 |
|----------|-------------------|
| 输入文件不存在 | `输入文件不存在: path/to/file.sb3` |
| sb2gs 反编译失败 | `sb2gs 反编译失败: ...` |
| AI 生成无结果 | `AI 代码生成失败：未生成任何文件` |
| goboscript 编译失败 | `编译失败: error at line...` |
| 修复后仍失败 | `编译失败且修复次数耗尽: ...` |
| goboscript 未找到 | `goboscript 编译器未找到: path` |
