#!/usr/bin/env python3
"""Batch build goboscript projects from a data directory into sb3 files."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path


def detect_binary(mode: str) -> Path:
    """Return the goboscript binary path for the selected cargo mode."""

    suffix = ".exe" if os.name == "nt" else ""
    local_binary = Path(__file__).resolve().parent / f"goboscript{suffix}"
    if local_binary.exists():
        return local_binary
    return Path("target") / mode / f"goboscript{suffix}"


def ensure_binary(mode: str) -> Path:
    """Ensure the goboscript binary is built and return its path."""

    binary = detect_binary(mode)
    if binary.exists():
        return binary

    cmd = ["cargo", "build"]
    if mode == "release":
        cmd.append("--release")
    print(f"[batch-build] Running {' '.join(cmd)}")
    subprocess.run(cmd, check=True)
    binary = detect_binary(mode)
    if not binary.exists():
        raise FileNotFoundError(
            "goboscript executable not found; ensure it exists next to this script or under target/<mode>."
        )
    return binary


def iter_projects(data_dir: Path) -> list[Path]:
    """Return all goboscript project directories under data_dir."""

    projects: list[Path] = []
    for entry in sorted(data_dir.iterdir()):
        if entry.is_dir() and entry.joinpath("goboscript.toml").exists():
            projects.append(entry)
    return projects


def build_projects(projects: list[Path], output_dir: Path, binary: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    for project in projects:
        project_name = project.name
        output_path = output_dir / f"{project_name}.sb3"
        cmd = [
            str(binary),
            "build",
            str(project),
            "--output",
            str(output_path),
        ]
        print(f"[batch-build] Building {project_name} -> {output_path}")
        subprocess.run(cmd, check=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    _root = Path(__file__).resolve().parent.parent
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=_root / "data" / "gs_Files",
        help="Directory containing goboscript projects (default: data/gs_Files)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=_root / "output",
        help="Directory to store generated sb3 files (default: output)",
    )
    parser.add_argument(
        "--mode",
        choices=("debug", "release"),
        default="release",
        help="Cargo build profile to use for the goboscript binary (default: release)",
    )
    parser.add_argument(
        "project",
        nargs="*",
        type=Path,
        help="Specific project directories to build (defaults to every project in data-dir)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    data_dir: Path = args.data_dir
    if not data_dir.exists():
        print(f"[batch-build] Data directory '{data_dir}' does not exist", file=sys.stderr)
        return 1

    projects = args.project or iter_projects(data_dir)
    if not projects:
        print("[batch-build] No goboscript projects found", file=sys.stderr)
        return 1

    binary = ensure_binary(args.mode)
    try:
        build_projects(projects, args.output_dir, binary)
    except subprocess.CalledProcessError as err:
        print(f"[batch-build] Command failed with exit code {err.returncode}", file=sys.stderr)
        return err.returncode

    print(f"[batch-build] Built {len(projects)} project(s) -> {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())