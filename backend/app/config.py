"""Settings from environment variables (all have defaults; see docker-compose.yml)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default):
    raw = os.environ.get(name)
    if raw is None:
        return default
    return type(default)(raw)


@dataclass
class Settings:
    sim_url: str = field(default_factory=lambda: _env("SIM_URL", "ws://localhost:7070/stream"))
    scenario: str = field(default_factory=lambda: _env("SCENARIO", "steady"))
    seed: int = field(default_factory=lambda: _env("SEED", 42))  # only to find the matching baseline
    db_path: str = field(default_factory=lambda: _env("DB_PATH", "data/decisions.sqlite"))
    results_dir: str = field(default_factory=lambda: _env("RESULTS_DIR", "results"))
    static_dir: str = field(default_factory=lambda: _env("STATIC_DIR", "static"))
    push_hz: float = field(default_factory=lambda: _env("PUSH_HZ", 20.0))
    speed: float = field(default_factory=lambda: _env("SPEED", 60.0))  # sim s per wall s
    # REORDER/UNASSIGN only when the job cannot start within this much wall time
    start_margin_wall_s: float = field(default_factory=lambda: _env("START_MARGIN_S", 1.0))
    retry_interval_sim_s: float = 5.0  # retry BLOCKED jobs this often (sim s)
    reorder_interval_sim_s: float = 30.0  # periodic queue re-optimisation (sim s)
    gap_timeout_s: float = 3.0  # a seq missing this long (wall) -> reconnect and resume
    settle_after_reconnect_s: float = 0.6
    http_port: int = field(default_factory=lambda: _env("HTTP_PORT", 8000))
    log_level: str = field(default_factory=lambda: _env("LOG_LEVEL", "INFO"))
