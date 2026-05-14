#!/usr/bin/env python3
"""
集成脚本：从微调模型获取gs代码 -> 写入项目 -> 生成sb3文件
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


def run_command(cmd: list[str], description: str) -> bool:
    """运行指定的命令。"""
    print(f"\n{'='*60}")
    print(f"{description}")
    print(f"{'='*60}\n")
    try:
        subprocess.run(cmd, check=True)
        return True
    except subprocess.CalledProcessError as e:
        print(f"[Error] 命令执行失败: {e}")
        return False


def main() -> int:
    parser = argparse.ArgumentParser(
        description="集成脚本：从模型获取gs文件 -> 生成sb3文件"
    )
    _root = Path(__file__).resolve().parent.parent
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=_root / "data" / "gs_Files",
        help="项目所在目录 (默认: data/gs_Files)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=_root / "output",
        help="sb3输出目录 (默认: output)",
    )
    parser.add_argument(
        "--skip-fetch",
        action="store_true",
        help="跳过从模型获取gs文件的步骤",
    )
    parser.add_argument(
        "--skip-build",
        action="store_true",
        help="跳过生成sb3文件的步骤",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="模型配置文件路径 (可选)",
    )
    parser.add_argument(
        "--api-key",
        type=str,
        default=None,
        help="模型API密钥 (可选)",
    )
    parser.add_argument(
        "--model-name",
        type=str,
        default=None,
        help="微调模型名称 (可选)",
    )

    args = parser.parse_args()

    success = True

    _root = Path(__file__).resolve().parent.parent
    _default_data = _root / "data" / "gs_Files"
    _default_output = _root / "output"

    # 第一步：从模型获取gs文件
    if not args.skip_fetch:
        fetch_cmd = ["python", "fetch_from_model.py"]
        if args.data_dir != _default_data:
            fetch_cmd.extend(["--data-dir", str(args.data_dir)])
        if args.config:
            fetch_cmd.extend(["--config", str(args.config)])
        if args.api_key:
            fetch_cmd.extend(["--api-key", args.api_key])
        if args.model_name:
            fetch_cmd.extend(["--model-name", args.model_name])

        success = run_command(fetch_cmd, "第一步：从微调模型获取gs文件")
        if not success:
            return 1

    # 第二步：生成sb3文件
    if not args.skip_build:
        build_cmd = ["python", "batch_build.py"]
        if args.data_dir != _default_data:
            build_cmd.extend(["--data-dir", str(args.data_dir)])
        if args.output_dir != _default_output:
            build_cmd.extend(["--output-dir", str(args.output_dir)])

        success = run_command(build_cmd, "第二步：生成sb3文件")
        if not success:
            return 1

    print(f"\n{'='*60}")
    print("✓ 所有步骤执行完成！")
    print(f"{'='*60}\n")

    return 0


if __name__ == "__main__":
    sys.exit(main())
