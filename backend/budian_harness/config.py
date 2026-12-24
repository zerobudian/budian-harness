from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    return int(value)


def resolve_ui_dir() -> Path | None:
    """Locate the static UI (`dist/`) for source checkouts and frozen builds.

    PyInstaller one-file sets ``sys._MEIPASS`` to the extraction dir and
    ``__file__`` lives inside it, so the source-relative default points at
    ``/tmp/.../dist`` which does not exist. ``build-sidecar.sh`` bundles the UI
    as ``dist/`` next to the extracted package, and ``sidecar_entry.py`` also
    exports ``BUDIAN_UI_DIR``; this helper keeps the CLI/dev path unchanged.
    """

    explicit = os.getenv("BUDIAN_UI_DIR")
    if explicit:
        return Path(explicit).expanduser()
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        bundled = Path(bundle) / "dist"
        if (bundled / "index.html").is_file():
            return bundled
    source = Path(__file__).resolve().parents[2] / "dist"
    return source


@dataclass(slots=True)
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(
        os.getenv("BUDIAN_DATA_DIR", "~/.budian-harness")
    ).expanduser())
    host: str = field(default_factory=lambda: os.getenv("BUDIAN_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: _env_int("BUDIAN_PORT", 8787))
    api_token: str | None = field(default_factory=lambda: os.getenv("BUDIAN_API_TOKEN") or None)
    # --mock 明确要求离线：即使本机配了带 Key 的供应商，也不要自动升级成 router
    # （否则「离线体验」会悄悄产生真实计费请求）。
    mock_only: bool = field(default_factory=lambda: _env_bool("BUDIAN_MOCK_ONLY", False))

    # 默认按设置页保存的供应商路由；只有显式 --mock / BUDIAN_PROVIDER=mock 才离线。
    provider: str = field(default_factory=lambda: os.getenv("BUDIAN_PROVIDER", "router"))
    opencode_api_key: str | None = field(default_factory=lambda: os.getenv("BUDIAN_OPENCODE_API_KEY") or None)
    opencode_base_url: str = field(default_factory=lambda: os.getenv(
        "BUDIAN_OPENCODE_BASE_URL", "https://opencode.ai/inference/go"
    ).rstrip("/"))
    deepseek_api_key: str | None = field(default_factory=lambda: os.getenv("BUDIAN_DEEPSEEK_API_KEY") or None)
    deepseek_base_url: str = field(default_factory=lambda: os.getenv(
        "BUDIAN_DEEPSEEK_BASE_URL", "https://api.deepseek.com"
    ).rstrip("/"))
    default_model: str | None = field(default_factory=lambda: os.getenv("BUDIAN_DEFAULT_MODEL") or None)
    user_agent: str = field(default_factory=lambda: os.getenv("BUDIAN_USER_AGENT", "budian-harness/1.0"))
    request_timeout: float = field(default_factory=lambda: float(os.getenv("BUDIAN_REQUEST_TIMEOUT", "600")))
    retry_attempts: int = field(default_factory=lambda: _env_int("BUDIAN_RETRY_ATTEMPTS", 5))
    retry_delay: float = field(default_factory=lambda: float(os.getenv("BUDIAN_RETRY_DELAY", "5")))
    max_tool_steps: int = field(default_factory=lambda: _env_int("BUDIAN_MAX_TOOL_STEPS", 50))
    # PRD §7：一次最多 8 个子代理（可配置，供压测/降配）。
    max_subagents: int = field(default_factory=lambda: _env_int("BUDIAN_MAX_SUBAGENTS", 8))

    approval_timeout: float = field(default_factory=lambda: float(os.getenv("BUDIAN_APPROVAL_TIMEOUT", "600")))
    question_timeout: float = field(default_factory=lambda: float(os.getenv("BUDIAN_QUESTION_TIMEOUT", "600")))
    native_search: bool = field(default_factory=lambda: _env_bool("BUDIAN_NATIVE_SEARCH", True))
    goal_auto_continue: bool = field(default_factory=lambda: _env_bool("BUDIAN_GOAL_AUTO_CONTINUE", True))
    # PRD:67 要求「一直唤起直至完成目标」。这里保留一个防失控安全阀：
    # 默认 100 轮（比旧默认 20 更接近 PRD 语义），可用环境变量调整；
    # 触顶时发 goal.continuation.stopped 事件说明原因，不静默。
    max_goal_continuations: int = field(default_factory=lambda: _env_int("BUDIAN_MAX_GOAL_CONTINUATIONS", 100))
    # 长任务稳态：进程重启后的自动恢复策略与上限。
    resume_policy: str = field(default_factory=lambda: (
        os.getenv("BUDIAN_RESUME_POLICY", "resume").strip().lower() or "resume"
    ))
    max_resume_attempts: int = field(default_factory=lambda: _env_int("BUDIAN_MAX_RESUME_ATTEMPTS", 3))
    # finish_reason=length 时的隐藏续写次数；到顶后为止输出截断。
    max_length_continuations: int = field(default_factory=lambda: _env_int("BUDIAN_MAX_LENGTH_CONTINUATIONS", 3))
    # 上下文超限后的强制压缩重试次数（仅无可见正文时）。
    max_overflow_retries: int = field(default_factory=lambda: _env_int("BUDIAN_MAX_OVERFLOW_RETRIES", 1))
    # 同一工具+规范化参数+结果指纹连续出现：第 N 次提醒，第 M 次终止。
    tool_loop_reminder_at: int = field(default_factory=lambda: _env_int("BUDIAN_TOOL_LOOP_REMINDER_AT", 3))
    tool_loop_abort_at: int = field(default_factory=lambda: _env_int("BUDIAN_TOOL_LOOP_ABORT_AT", 5))
    # 子代理 assignment 的返工次数和嵌套深度上限。
    max_rework_rounds: int = field(default_factory=lambda: _env_int("BUDIAN_MAX_REWORK_ROUNDS", 3))
    max_assignment_depth: int = field(default_factory=lambda: _env_int("BUDIAN_MAX_ASSIGNMENT_DEPTH", 3))
    tool_output_limit: int = field(default_factory=lambda: _env_int("BUDIAN_TOOL_OUTPUT_LIMIT", 50_000))
    # 工具结果落库上限：PRD 要求原始轨迹可完整回读，默认放宽到 2M 字符。
    max_stored_tool_chars: int = field(default_factory=lambda: _env_int("BUDIAN_STORED_TOOL_LIMIT", 2_000_000))
    # 超过该字符数的工具结果不再整段塞进上下文/事件，而是落盘到
    # <data_dir>/tool-outputs/<trace_id>.txt，模型只看到「头 + 回执 + 尾」。
    # 0 表示关闭外置（回退到旧的整段保留行为）。第 27 轮消融：64 KiB
    # 阈值比 32 KiB 少约 288 模型 token/条，并保留中等输出的 read_history 全文。
    tool_output_externalize_threshold: int = field(default_factory=lambda: _env_int(
        "BUDIAN_TOOL_OUTPUT_EXTERNALIZE", 65_536
    ))

    # Compact before the context window fills; default is 75% (overridable).
    compact_threshold: float = field(default_factory=lambda: float(os.getenv("BUDIAN_COMPACT_THRESHOLD", "0.75")))
    # 上传附件回收：data_dir/uploads 里的文件以前永不删除，反复上传会占满磁盘。
    # 启动时清理超过保留期且未被排队消息引用的上传；默认 7 天，<=0 表示不清理。
    upload_retention_days: float = field(default_factory=lambda: float(os.getenv("BUDIAN_UPLOAD_RETENTION_DAYS", "7")))
    # 外置工具输出（<data_dir>/tool-outputs）的保留期：只写不删会把磁盘吃满。
    # 事件本身仍可 read_history 回读，文件只是完整副本；<=0 表示不清理。
    tool_output_retention_days: float = field(default_factory=lambda: float(os.getenv("BUDIAN_TOOL_OUTPUT_RETENTION_DAYS", "30")))
    # 全局缓存预热（prewarm.py）：部分供应商数分钟内就会丢弃前缀缓存。
    # 开启后，后台按 interval 秒对「本进程最近请求过的会话」重放相同前缀 +
    # 一个极小 "OK"，刷新供应商侧缓存 TTL。会消耗少量 token，可用环境变量关闭。
    cache_prewarm: bool = field(default_factory=lambda: _env_bool("BUDIAN_CACHE_PREWARM", True))
    cache_prewarm_interval: float = field(default_factory=lambda: float(
        os.getenv("BUDIAN_CACHE_PREWARM_INTERVAL", "300")
    ))
    cache_prewarm_max_sessions: int = field(default_factory=lambda: _env_int(
        "BUDIAN_CACHE_PREWARM_MAX_SESSIONS", 3
    ))
    cache_prewarm_max_tokens: int = field(default_factory=lambda: _env_int(
        "BUDIAN_CACHE_PREWARM_MAX_TOKENS", 1
    ))
    serve_ui: bool = field(default_factory=lambda: _env_bool("BUDIAN_SERVE_UI", True))
    ui_dir: Path | None = field(default_factory=resolve_ui_dir)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "harness.sqlite3"

    @property
    def tool_outputs_dir(self) -> Path:
        return self.data_dir / "tool-outputs"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    def ensure_dirs(self) -> None:
        self.data_dir = self.data_dir.expanduser().resolve()
        # L7：数据目录、上传目录与工具输出目录只允许本用户访问；对已存在的
        # 旧目录也收紧权限（迁移）。
        for directory in (
            self.data_dir,
            self.uploads_dir,
            self.tool_outputs_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(directory, 0o700)
            except OSError:
                pass
