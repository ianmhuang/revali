"""Engine registry. Adding a CLI = one module here, its two lines below and an
[engines.<name>] table in defaults.toml; removing one = taking those out. What a CLI has in
common with the others is in base.py, and an engine module never uses another engine's code
(tests/test_engine_shared.py checks both)."""

from typing import Dict, List, Type

from revali.config import Config, ConfigError, EngineCfg
from revali.engines.agy import AgyEngine
from revali.engines.base import Engine, EngineRequest, EngineResult  # noqa: F401  (re-exported)
from revali.engines.claude import ClaudeEngine
from revali.engines.codex import CodexEngine

ENGINES: Dict[str, Type[Engine]] = {
    ClaudeEngine.name: ClaudeEngine,
    AgyEngine.name: AgyEngine,
    CodexEngine.name: CodexEngine,
}


def available() -> List[str]:
    return sorted(ENGINES)


def get_engine(name: str, cfg: EngineCfg) -> Engine:
    if name not in ENGINES:
        raise ConfigError(
            ["engine '%s' is not implemented (available: %s)" % (name, ", ".join(available()))]
        )
    return ENGINES[name](cfg)


def for_role(cfg: Config, role: str) -> Engine:
    """role: 'review' or 'validate'; the name-to-role mapping lives in Config.engine_for."""
    engine_cfg = cfg.engine_for(role)
    return get_engine(engine_cfg.name, engine_cfg)
