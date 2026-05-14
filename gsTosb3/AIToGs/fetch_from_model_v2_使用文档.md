# fetch_from_model_v2.py 使用文档（中文）

## 1. 脚本作用

`fetch_from_model_v2.py` 用于调用大模型为 GoboScript 工程生成或重写 `.gs` 文件，并直接写回到对应工程目录。

核心特点：
- 自动扫描项目结构（`goboscript.toml`、`assets`、已有 `.gs`）构建上下文提示词。
- 支持多模型回退（主模型失败后按顺序尝试后备模型）。
- 支持从 `content`、`reasoning_content`、分段文本等多种格式中提取代码。
- 会按目标工程期望文件名对齐，尽量避免写入无关文件。

---

## 2. 运行前准备

### 2.1 Python 环境

建议 Python 3.9+，并安装依赖：

```bash
pip install requests
```

### 2.2 目录结构要求

默认从 `data/gs_Files` 目录读取项目。每个项目目录应包含：
- `goboscript.toml`
- 若干 `.gs`
- 可选 `assets/`

示例：

```text
data/gs_Files/
  Skipiste/
    goboscript.toml
    stage.gs
    Skikatze.gs
    Hindernis.gs
    assets/
```

### 2.3 API 配置

脚本内部有默认配置常量：
- `MODEL_API_KEY`
- `MODEL_NAME`
- `MODEL_API_ENDPOINT`
- `FALLBACK_MODELS`

也可以在命令行临时覆盖，见第 4 节。

---

## 3. 基本用法

### 3.1 处理 data 下全部项目

```bash
python fetch_from_model_v2.py
```

### 3.2 只处理指定项目

```bash
python fetch_from_model_v2.py data/gs_Files/Skipiste
```

### 3.3 一次处理多个指定项目

```bash
python fetch_from_model_v2.py data/gs_Files/Skipiste data/gs_Files/Papagei
```

### 3.4 指定数据目录

```bash
python fetch_from_model_v2.py --data-dir test/data
```

### 3.5 打开调试输出

```bash
python fetch_from_model_v2.py --debug
```

---

## 4. 命令行参数说明

- `--data-dir`
  - 项目根目录，默认 `data/gs_Files`
  - 示例：`--data-dir test/data`

- `--config`
  - JSON 配置文件路径（可选）
  - 示例：`--config model_config.json`

- `--api-key`
  - 覆盖脚本内 API Key

- `--model-name`
  - 覆盖主模型名称

- `--api-endpoint`
  - 覆盖 API 端点
  - 需使用完整 OpenAI 兼容路径，例如：`https://xxx/v1/chat/completions`

- `--fallback-models`
  - 覆盖后备模型列表，逗号分隔
  - 示例：`--fallback-models "modelA,modelB,modelC"`

- `--debug`
  - 打印详细诊断信息（响应字段长度、解析路径、命中文件数等）

- `project`（位置参数，可多个）
  - 指定要处理的项目目录
  - 不填则处理 `--data-dir` 下全部项目

---

## 5. 推荐执行流程

### 步骤 1：先生成 `.gs`

```bash
python fetch_from_model_v2.py --data-dir data/gs_Files --debug
```

### 步骤 2：再编译验证

```bash
python batch_build.py data/gs_Files
```

如果你在 `test` 目录做隔离测试：

```bash
python test/fetch_from_model_v2.py --data-dir test/data --debug
python test/batch_build.py --data-dir test/data
```

---

## 6. 常见问题

### 6.1 返回 200 但没有可用代码

可能原因：
- 模型输出了说明文本或推理内容，不是标准代码块。
- 输出结构不稳定。

建议：
- 加 `--debug` 查看解析分支。
- 配置更稳定模型。
- 增加 `--fallback-models`。

### 6.2 报网络错误或代理错误

表现：`ProxyError`、连接超时、远端断开。

建议：
- 检查网络和代理设置。
- 重试。
- 切换可用端点或模型。

### 6.3 生成后编译失败

这是常见情况，建议将本脚本与自动修复脚本联用：
- `test/auto_repair_build.py`
- `test/generate_once_repair_loop.py`

---

## 7. Windows 示例（Conda 环境）

```powershell
D:/AI/anaconda/envs/pytorch39/python.exe fetch_from_model_v2.py data/gs_Files/Skipiste --debug
```

批量示例：

```powershell
D:/AI/anaconda/envs/pytorch39/python.exe fetch_from_model_v2.py --data-dir data/gs_Files --debug
```

---

## 8. 注意事项

- 脚本会直接覆盖目标项目中的 `.gs` 文件，建议先做好备份或使用 Git。
- 若只想在测试区验证，请使用独立的测试目录。
- 生成成功不代表一定可编译，务必执行编译步骤确认。
