"""配置契约测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

from agentos.core.config import (
    RuntimeConfig,
    SchedulerConfig,
    default_config,
    load_config,
)
from agentos.core.errors import ConfigError


def write_config(tmp_path: Path, content: str) -> Path:
    file = tmp_path / "kernel.yaml"
    file.write_text(content, encoding="utf-8")
    return file


def test_default_config_values() -> None:
    config = default_config()
    assert config.db_path == ":memory:"
    assert config.runtime.max_steps == 20
    assert config.scheduler.max_concurrent_runs == 4
    assert config.scheduler.starvation_ticks == 3


def test_runtime_rejects_non_positive_max_steps() -> None:
    with pytest.raises(ConfigError):
        RuntimeConfig(max_steps=0)


def test_runtime_rejects_non_positive_timeout() -> None:
    with pytest.raises(ConfigError):
        RuntimeConfig(timeout_s=0)


def test_runtime_rejects_temperature_out_of_range() -> None:
    with pytest.raises(ConfigError):
        RuntimeConfig(temperature=2.5)


def test_runtime_rejects_non_positive_max_tokens() -> None:
    with pytest.raises(ConfigError):
        RuntimeConfig(max_tokens=0)


def test_scheduler_rejects_zero_concurrency() -> None:
    with pytest.raises(ConfigError):
        SchedulerConfig(max_concurrent_runs=0)


def test_scheduler_rejects_negative_retry_limit() -> None:
    with pytest.raises(ConfigError):
        SchedulerConfig(retry_limit=-1)


def test_scheduler_rejects_short_backoff_sequence() -> None:
    with pytest.raises(ConfigError):
        SchedulerConfig(retry_limit=3, retry_backoff_s=(1.0,))


def test_scheduler_rejects_zero_starvation_ticks() -> None:
    with pytest.raises(ConfigError):
        SchedulerConfig(starvation_ticks=0)


def test_load_config_with_none_returns_default() -> None:
    assert load_config(None) == default_config()


def test_load_config_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_config(tmp_path / "absent.yaml")


def test_load_config_invalid_yaml_raises(tmp_path: Path) -> None:
    file = write_config(tmp_path, "runtime: [")
    with pytest.raises(ConfigError):
        load_config(file)


def test_load_config_rejects_non_mapping_top_level(tmp_path: Path) -> None:
    file = write_config(tmp_path, "- a\n- b\n")
    with pytest.raises(ConfigError):
        load_config(file)


def test_load_config_rejects_unknown_top_level_key(tmp_path: Path) -> None:
    file = write_config(tmp_path, "unknown: 1\n")
    with pytest.raises(ConfigError):
        load_config(file)


def test_load_config_rejects_unknown_runtime_key(tmp_path: Path) -> None:
    file = write_config(tmp_path, "runtime:\n  mystery: 1\n")
    with pytest.raises(ConfigError):
        load_config(file)


def test_load_config_rejects_non_mapping_section(tmp_path: Path) -> None:
    file = write_config(tmp_path, "runtime: 3\n")
    with pytest.raises(ConfigError):
        load_config(file)


def test_load_config_empty_file_returns_default(tmp_path: Path) -> None:
    file = write_config(tmp_path, "")
    assert load_config(file) == default_config()


def test_load_config_reads_full_file(tmp_path: Path) -> None:
    file = write_config(
        tmp_path,
        "\n".join(
            [
                "runtime:",
                "  max_steps: 7",
                "  temperature: 0.5",
                "scheduler:",
                "  max_concurrent_runs: 2",
                "  retry_backoff_s: [1.5, 3.0]",
                "db_path: data/test.db",
                "policy_path: configs/permission.yaml",
                "data_dir: data",
            ]
        ),
    )
    config = load_config(file)
    assert config.runtime.max_steps == 7
    assert config.runtime.temperature == 0.5
    assert config.scheduler.max_concurrent_runs == 2
    assert config.scheduler.retry_backoff_s == (1.5, 3.0)
    assert config.db_path == "data/test.db"
    assert config.policy_path == "configs/permission.yaml"
    assert config.data_dir == "data"
