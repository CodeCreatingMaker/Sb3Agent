"""全局配置"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ModelConfig:
    api_key: str = ""
    api_endpoint: str = "https://api.ikuncode.cc/v1/chat/completions"
    model_name: str = "gemini-3.1-pro-preview"
    fallback_models: list[str] = field(default_factory=lambda: [
        "Qwen/Qwen3.5-35B-A3B",
        "Qwen/Qwen3.5-122B-A10B",
    ])
    temperature: float = 0.3
    max_tokens: int = 4096
    timeout: int = 180

    @classmethod
    def from_env(cls) -> ModelConfig:
        return cls(
            api_key=os.getenv("MODEL_API_KEY", ""),
            api_endpoint=os.getenv("MODEL_API_ENDPOINT", "https://api.ikuncode.cc/v1/chat/completions"),
            model_name=os.getenv("MODEL_NAME", "gemini-3.1-pro-preview"),
        )


@dataclass
class DockerConfig:
    image: str = "node:20-slim"
    memory_limit: str = "128m"
    cpu_period: int = 100000
    cpu_quota: int = 50000
    network_disabled: bool = True
    timeout_seconds: int = 10
    pids_limit: int = 50
    read_only: bool = True


@dataclass
class EvaluatorConfig:
    max_execution_time: int = 10
    max_memory_mb: int = 128
    max_output_size: int = 65536
    docker: DockerConfig = field(default_factory=DockerConfig)


@dataclass
class AgentConfig:
    project_root: Path = field(default_factory=lambda: Path(__file__).resolve().parent.parent)
    model: ModelConfig = field(default_factory=ModelConfig.from_env)
    evaluator: EvaluatorConfig = field(default_factory=EvaluatorConfig)
    goboscript_bin: Path = field(default_factory=lambda: Path(""))
    language_docs_dir: Path = field(default_factory=lambda: Path(""))
    sb2gs_src_dir: Path = field(default_factory=lambda: Path(""))
    ai_to_gs_dir: Path = field(default_factory=lambda: Path(""))
    sb3_input_dir: Path = field(default_factory=lambda: Path(""))
    gs_projects_dir: Path = field(default_factory=lambda: Path(""))
    output_dir: Path = field(default_factory=lambda: Path(""))
    max_repair_attempts: int = 6
    max_conversation_turns: int = 5

    def __post_init__(self):
        def _is_unset(p: Path) -> bool:
            return str(p) in ("", ".")

        if _is_unset(self.goboscript_bin) or not self.goboscript_bin.exists():
            candidate = self.project_root / "gsTosb3" / "goboscript.exe"
            if candidate.exists():
                self.goboscript_bin = candidate
        if _is_unset(self.language_docs_dir) or not self.language_docs_dir.exists():
            candidate = self.project_root / "gsTosb3" / "language"
            if candidate.exists():
                self.language_docs_dir = candidate
        if _is_unset(self.sb2gs_src_dir) or not self.sb2gs_src_dir.exists():
            candidate = self.project_root / "sb2gs" / "src"
            if candidate.exists():
                self.sb2gs_src_dir = candidate
        if _is_unset(self.ai_to_gs_dir) or not self.ai_to_gs_dir.exists():
            candidate = self.project_root / "gsTosb3" / "AIToGs"
            if candidate.exists():
                self.ai_to_gs_dir = candidate
        if _is_unset(self.sb3_input_dir):
            self.sb3_input_dir = self.project_root / "data" / "sb3_Files"
        if _is_unset(self.gs_projects_dir):
            self.gs_projects_dir = self.project_root / "data" / "gs_Files"
        if _is_unset(self.output_dir):
            self.output_dir = self.project_root / "output"
