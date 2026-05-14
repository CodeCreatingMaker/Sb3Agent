# GS代码识别和调试指南

本文档说明如何识别和验证模型返回的GS代码，以及如何调试问题。

## 快速诊断

### 方式1：启用调试模式

运行脚本时添加 `--debug` 标志以查看详细的API响应和诊断信息：

```bash
python fetch_from_model.py --debug
```

输出示例：
```
[FruitCatching-15]
  [Fetching] 从模型获取 FruitCatching-15 的gs文件...
  [DEBUG] API响应: {"choices": [{"message": {"content": "{\"Apple.gs\": ...}"}}]}...
  [DEBUG] Content字段内容: {"Apple.gs": "// code...", ...}...
  [Parsed] 成功解析 3 个GS文件: ['Apple.gs', 'Bananas.gs', 'Bowl.gs']
  [Fetched] 获取到 3 个文件的内容
    ✓ 写入: Apple.gs
    ✓ 写入: Bananas.gs
    ✓ 写入: Bowl.gs
  [Success] 成功写入 3 个文件
```

### 方式2：手动测试模型API

创建测试脚本 `test_model_api.py`：

```python
import requests
import json
import os

# 配置
API_KEY = os.getenv("MODEL_API_KEY", "your-key")
MODEL_NAME = os.getenv("MODEL_NAME", "your-model")
API_ENDPOINT = os.getenv("MODEL_API_ENDPOINT", "https://api.openai.com/v1/chat/completions")

# 测试请求
headers = {
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json",
}

payload = {
    "model": MODEL_NAME,
    "messages": [
        {
            "role": "user",
            "content": 'Generate a simple .gs file for a project named "Test". Return it as JSON: {"Test.gs": "// gs code here"}'
        }
    ],
    "temperature": 0.7,
}

print("发送请求到模型API...")
print(f"端点: {API_ENDPOINT}")
print(f"模型: {MODEL_NAME}")
print()

response = requests.post(API_ENDPOINT, json=payload, headers=headers)
print(f"状态码: {response.status_code}")
print(f"响应内容:\n{json.dumps(response.json(), indent=2)}")
```

运行：
```bash
python test_model_api.py
```

## GS代码验证

### 验证1：检查文件名

有效的GS文件名应以 `.gs` 结尾：

```python
# ✓ 有效
"Apple.gs"
"stage.gs"
"Spieler.gs"

# ✗ 无效
"apple"           # 缺少扩展名
"config.json"     # 不是gs文件
"README"          # 缺少扩展名
```

脚本会自动添加 `.gs` 扩展名，但最好在模型提示词中明确要求。

### 验证2：检查GS代码关键字

有效的GS代码应包含以下至少一个关键字：

**事件块（Event）**：
- `when flag clicked`
- `when this sprite clicked`
- `when key [space] pressed`
- `broadcast`, `receive`

**控制块（Control）**：
- `repeat`, `forever`, `if...then...end`
- `wait [N] seconds`, `stop`

**运动块（Motion）**：
- `move [N] steps`, `turn [N] degrees`
- `go to [x] [y]`, `glide`

**变量和列表**：
- `set [var] to`, `change [var] by`
- `show variable`, `hide variable`

**感知块（Sensing）**：
- `touching`, `distance`, `key [space] pressed`
- `mouse x`, `mouse y`

### 验证3：检查代码结构

有效的GS代码通常有以下结构：

```gs
// 这是一个有效的GS脚本

when flag clicked
  repeat forever
    move 10 steps
    if <touching [edge]>
      turn 180 degrees
    end
  end
end

// 另一个脚本块
when this sprite clicked
  broadcast [message]
end
```

**关键特征**：
- 包含 `when` (事件)
- 包含块结构：`if...end`, `repeat...end`, `forever...end` 等
- 使用 `//` 或 `/* */` 注释
- 使用proper indentation
- 变量用 `[variable]` 括起

### 常见无效代码示例

❌ **缺少事件块**：
```gs
move 10 steps
turn 90 degrees
```
应该是：
```gs
when flag clicked
  move 10 steps
  turn 90 degrees
end
```

❌ **block嵌套不正确**：
```gs
when flag clicked
  repeat 10 times
    move 10 steps
end
end  // 多余的end
```

❌ **使用Scratch的积木名称而不是GS语法**：
```
// 错误 - 这是Scratch积木名
move (10) steps

// 正确 - 这是GS语法
move 10 steps
```

## 完整项目的模型输出示例

### 输入

项目：`FruitCatching-15` 需要的文件列表：
```toml
[sprite]
Apple = "Apple.gs"
Bananas = "Bananas.gs"
Bowl = "Bowl.gs"

[stage]
script = "stage.gs"
```

### 预期的模型返回

OpenAI API风格：
```json
{
  "choices": [
    {
      "message": {
        "content": "{\"Apple.gs\": \"// Sprite for catching apples\\nwhen flag clicked\\n  set size to 100\\n  forever\\n    move 3 steps\\n    if <touching [Bowl]>\\n      broadcast [caught]\\n    end\\n  end\\nend\\n\", \"Bananas.gs\": \"// Sprite for bananas\\nwhen flag clicked\\n  set x to 200\\n  wait 0.2 seconds\\nend\\n\", \"Bowl.gs\": \"// Player sprite\\nwhen flag clicked\\n  set x to 0\\n  repeat until <key [space] pressed>\\n    if <mouse x > x>\\n      set x to 300\\n    end\\n  end\\nend\\n\", \"stage.gs\": \"// Stage setup\\nwhen flag clicked\\n  set background to [white]\\n  wait 1 seconds\\nend\\n\"}"
      }
    }
  ]
}
```

### 脚本识别过程

1. ✓ 提取 `content` 字段 (该字段本身是JSON字符串)
2. ✓ JSON解析第二层得到文件字典
3. ✓ 验证每个文件：
   - 检查扩展名 → "Apple.gs" ✓
   - 检查内容长度 → 非空 ✓
   - 检查关键字 → 包含 "when", "move", "set" ✓
4. ✓ 输出：3个有效文件

## 调试常见问题

### 问题1：模型返回的不是字典

症状：
```
[Warning] 模型返回的不是非空字典。返回类型: list, 长度: 5
```

原因：模型返回了列表而不是JSON对象

解决：
1. 检查模型提示词，确保末尾：
   ```
   Return ONLY a JSON object: {"filename.gs": "code..."}
   ```
2. 或修改脚本处理列表格式

### 问题2：JSON解析失败

症状：
```
[Warning] 第一次JSON解析失败: Expecting value: line 1 column 1
尝试从markdown代码块提取...
```

原因：返回的不是有效JSON

解决：
1. 启用 `--debug` 查看实际返回
2. 检查API响应格式
3. 修改提示词确保返回有效JSON
4. 检查是否需要base64解码等

### 问题3：文件名不是.gs

症状：
```
⚠ apple.gs - 不是有效的GS文件名
```

解决：
1. 模型提示词中明确说明使用项目的实际文件名
2. 或脚本自动添加 .gs 后缀

### 问题4：代码看起来无效

症状：
```
⚠ Apple.gs - 代码不看起来像有效的GS代码（缺少关键字或块结构）
```

解决：
1. 检查代码内容（使用--debug）
2. 改进模型提示词，包含更详细的示例
3. 调整脚本中的 `GS_KEYWORDS` 列表以识别特定的GS方言

## 自定义GS关键字（高级）

如果您的GS方言使用不同的关键字，编辑 `fetch_from_model.py` 中的：

```python
GS_KEYWORDS = {
    "event": ["when", "broadcast", "receive", "on"],  # 添加自定义关键字
    "control": ["repeat", "forever", "if", "else", "wait", "stop", "loop"],
    "motion": ["move", "turn", "go", "glide", "set", "change"],
    "sensing": ["touching", "distance", "key", "mouse"],
    "variables": ["set", "change", "show", "hide", "ask"],
}
```

## 完整的模型提示词（推荐）

为获得最佳结果，在调用模型时使用以下提示词模板：

```
You are a GoboScript (GS) code generator for educational programming.

Project: {project_name}

Generate COMPLETE .gs files for the following sprites and stage:
{file_list}

Requirements:
1. Return ONLY a single JSON object with NO explanation
2. Use valid GoboScript syntax with proper block structure
3. Each value must be complete, ready-to-run code
4. Include comments (// for single line, /* */ for blocks)
5. Use proper when blocks for initialization and event handling
6. Make the code educational and beginner-friendly

Response format (JSON):
{{
  "Apple.gs": "// complete gs code",
  "Bananas.gs": "// complete gs code",
  "stage.gs": "// complete gs code"
}}

Remember:
- Block keywords: when, repeat, forever, if, else, wait, stop
- Motion: move, turn, set, change, go to, glide
- Use [variable], [sprite name], [key] for values
- Proper indentation with 2 spaces
- All blocks must end with 'end' keyword
```

## 测试流程

1. **测试单个项目**
   ```bash
   python fetch_from_model.py data/gs_Files/FruitCatching-15 --debug
   ```

2. **查看生成的文件**
   ```bash
   cat data/gs_Files/FruitCatching-15/Apple.gs
   ```

3. **验证文件格式**
   ```bash
   python -c "import sys; code=open('data/gs_Files/FruitCatching-15/Apple.gs').read(); print('GS关键字:', any(kw in code for kw in ['when', 'move', 'repeat']))"
   ```

4. **测试完整构建**
   ```bash
   python fetch_from_model.py --debug
   python batch_build.py
   ```

## 文档和参考

- 详细格式规范 → [MODEL_FORMAT_SPEC.md](MODEL_FORMAT_SPEC.md)
- 工作流程指南 → [WORKFLOW_GUIDE.md](WORKFLOW_GUIDE.md)
- 脚本获取文档 → [FETCH_FROM_MODEL.md](FETCH_FROM_MODEL.md)
