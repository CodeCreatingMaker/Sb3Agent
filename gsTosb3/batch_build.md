# 批量构建脚本使用指南

本文档介绍如何使用 `tools/batch_build.py` 将位于 `data/gs_Files/` 目录下的多个 goboscript 项目（从 `.sb3` 转换而来）批量编译为存放在 `output/` 目录中的 `.sb3` 文件。

## 目标

`batch_build.py` 用来自动化重复的 `goboscript build` 操作，为每个项目生成统一命名的 Scratch 文件，并集中保存到同一个输出目录。

## 环境要求

1. Python 3.8 及以上版本
2. Rust 工具链（用于编译 goboscript 可执行文件）
3. 已克隆 goboscript 仓库，并将各项目放在 `data/gs_Files/` 目录下

每个项目目录必须包含 `goboscript.toml`，并存放 `stage.gs` 以及所有角色的 `.gs` 脚本。

## 基本使用方法

在仓库根目录执行：

```bash
python batch_build.py
```

默认行为：

- 读取 `data/gs_Files/` 作为源目录
- 将结果写入 `output/` 目录
- 使用 goboscript 的 `release` 构建配置

示例输出：

```
[batch-build] Running cargo build --release
[batch-build] Building FruitCatching-21 -> output/FruitCatching-21.sb3
...
[batch-build] Built 17 project(s) -> output
```

执行完成后，`output/` 会出现与项目同名的 `.sb3` 文件，命名规则为 `<项目目录>.sb3`。

## 可选参数

| 参数 | 功能说明 |
| --- | --- |
| `--data-dir PATH` | 指定自定义项目源目录，默认值为 `data/gs_Files/`。 |
| `--output-dir PATH` | 指定 `.sb3` 输出目录，默认值为 `output/`。 |
| `--mode {debug,release}` | 选择使用 `cargo` 的哪种构建配置，默认值为 `release`。 |
| `project ...` | 指定一个或多个项目路径，仅构建这些项目；若不提供，则会扫描 `data-dir` 下的所有子目录，凡是含有 `goboscript.toml` 的目录都会被构建。 |

### 仅构建部分项目

```bash
python tools/batch_build.py data/gs_Files/Fangen data/gs_Files/Pong
```

### 自定义目录

```bash
python tools/batch_build.py \
  --data-dir converted_projects \
  --output-dir sb3_exports
```

### 使用 Debug 可执行文件

```bash
python tools/batch_build.py --mode debug
```

## 工作原理

1. 检查 `target/<mode>/goboscript` 是否存在，若不存在则执行 `cargo build`（或 `cargo build --release`）。
2. 扫描 `data-dir`（或使用命令行指定的项目）中包含 `goboscript.toml` 的目录。
3. 对每个项目执行：

   ```bash
   target/<mode>/goboscript build <project> --output <output-dir>/<name>.sb3
   ```

4. 若 `output-dir` 不存在则自动创建。

## 错误处理

- 如果执行命令失败（例如 goboscript 构建出错），脚本会停止并打印退出码。
- 当源目录缺失或没有找到任何项目时，会输出明确的错误信息并以非零状态退出。

## 使用建议

- 确保每个项目目录中的资源和 `.gs` 文件符合 goboscript 的要求。
- 如果需要追踪生成的 `.sb3` 文件，可考虑单独对 `output/` 目录做版本控制。
- 频繁调试时可使用 `--mode debug` 以缩短构建时间。

## 相关工具

- `tools/run.py --validate`：构建并校验单个项目。
- `tools/sb3.py`：检查或验证生成的 `.sb3` 文件。

借助 `batch_build.py`，即可快速、稳定地管理大量转换后的 goboscript 项目。