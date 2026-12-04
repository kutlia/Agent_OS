"""简报命令行入口单体测试（模块 C）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from agentos.apps.digest import cli
from agentos.apps.digest.pipeline import DigestResult
from agentos.core.config import KernelConfig
from agentos.core.errors import ConfigError


class FakeKernel:
    def __init__(self) -> None:
        self.bus = object()
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakePipeline:
    def __init__(self, result: DigestResult) -> None:
        self._result = result

    def run(self, *, date: str, topic: str) -> DigestResult:
        return self._result


def digest_result(status: str) -> DigestResult:
    return DigestResult(
        run_ids=("run_1", "run_2"),
        output_path="data/digest/digest-2026-11-08.md",
        paper_count=1,
        status=status,
    )


def test_help_returns_zero() -> None:
    assert cli.main(["--help"]) == 0


def test_missing_required_date_returns_two() -> None:
    assert cli.main([]) == 2


@pytest.mark.parametrize("value", ["2026-13-01", "20261108", "2026-1-1", "abc"])
def test_invalid_date_returns_two(value: str) -> None:
    assert cli.main(["--date", value]) == 2


def test_config_error_returns_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(_path: str) -> KernelConfig:
        raise ConfigError("配置缺失")

    monkeypatch.setattr(cli, "load_config", boom)
    assert cli.main(["--date", "2026-11-08"]) == 1
    assert "config_error" in capsys.readouterr().err


def test_missing_api_key_returns_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(cli, "load_config", lambda _path: KernelConfig())
    assert cli.main(["--date", "2026-11-08"]) == 1


def test_success_prints_json_and_returns_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    kernel = FakeKernel()
    monkeypatch.setattr(cli, "load_config", lambda _path: KernelConfig())
    monkeypatch.setattr(cli, "OpenAICompatibleClient", lambda **_: object())
    monkeypatch.setattr(cli, "AgentOS", lambda **_: kernel)
    monkeypatch.setattr(cli, "DigestPipeline", lambda *_a, **_k: FakePipeline(digest_result("succeeded")))

    code = cli.main(["--date", "2026-11-08", "--topic", "网络安全"])

    assert code == 0
    payload: Any = json.loads(capsys.readouterr().out)
    assert payload["run_ids"] == ["run_1", "run_2"]
    assert payload["status"] == "succeeded"
    assert kernel.closed is True


def test_failed_status_returns_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "load_config", lambda _path: KernelConfig())
    monkeypatch.setattr(cli, "OpenAICompatibleClient", lambda **_: object())
    monkeypatch.setattr(cli, "AgentOS", lambda **_: FakeKernel())
    monkeypatch.setattr(cli, "DigestPipeline", lambda *_a, **_k: FakePipeline(digest_result("failed")))

    assert cli.main(["--date", "2026-11-08"]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "failed"


def test_corpus_path_forwarded(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    captured: dict[str, Any] = {}

    def build(_kernel: Any, **kwargs: Any) -> FakePipeline:
        captured.update(kwargs)
        return FakePipeline(digest_result("succeeded"))

    monkeypatch.setattr(cli, "load_config", lambda _path: KernelConfig())
    monkeypatch.setattr(cli, "OpenAICompatibleClient", lambda **_: object())
    monkeypatch.setattr(cli, "AgentOS", lambda **_: FakeKernel())
    monkeypatch.setattr(cli, "DigestPipeline", build)

    corpus = str(tmp_path / "papers.json")
    cli.main(["--date", "2026-11-08", "--corpus", corpus, "--output", str(tmp_path / "out")])

    assert captured["corpus_path"] == corpus
    assert captured["output_dir"] == str(tmp_path / "out")
