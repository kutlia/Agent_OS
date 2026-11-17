"""权限控制单体测试（模块 C）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from agentos.control.permission import PolicyPermissionEngine, load_policy
from agentos.core.errors import ConfigError
from agentos.core.models import PermissionDecision, PermissionPolicy

VALID_POLICY = """
roles:
  reader:
    default: deny
    rules:
      - tool: search_papers
        decision: allow
      - tool: read_file
        path: "data/papers/*"
        decision: allow
      - tool: send_email
        decision: confirm
"""


def write_policy(tmp_path: Path, content: str) -> Path:
    file = tmp_path / "permission.yaml"
    file.write_text(content, encoding="utf-8")
    return file


def test_load_policy_parses_roles_and_rules(tmp_path: Path) -> None:
    policy = load_policy(write_policy(tmp_path, VALID_POLICY))
    assert isinstance(policy, PermissionPolicy)
    reader = policy.roles["reader"]
    assert reader.default is PermissionDecision.DENY
    assert len(reader.rules) == 3
    assert reader.rules[0].decision is PermissionDecision.ALLOW


def test_load_policy_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_policy(tmp_path / "absent.yaml")


def test_load_policy_invalid_yaml_raises(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_policy(write_policy(tmp_path, "roles: ["))


def test_load_policy_rejects_non_mapping_top_level(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_policy(write_policy(tmp_path, "- a\n"))


def test_load_policy_rejects_unknown_top_level_key(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_policy(write_policy(tmp_path, "roles: {}\nextra: 1\n"))


def test_load_policy_rejects_missing_default(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_policy(write_policy(tmp_path, "roles:\n  reader:\n    rules: []\n"))


def test_load_policy_rejects_invalid_decision(tmp_path: Path) -> None:
    content = "roles:\n  reader:\n    default: maybe\n"
    with pytest.raises(ConfigError):
        load_policy(write_policy(tmp_path, content))


def test_load_policy_rejects_rule_unknown_field(tmp_path: Path) -> None:
    content = (
        "roles:\n"
        "  reader:\n"
        "    default: deny\n"
        "    rules:\n"
        "      - tool: a\n"
        "        decision: allow\n"
        "        why: x\n"
    )
    with pytest.raises(ConfigError):
        load_policy(write_policy(tmp_path, content))


def test_load_policy_rejects_rule_without_tool(tmp_path: Path) -> None:
    content = "roles:\n  reader:\n    default: deny\n    rules:\n      - decision: allow\n"
    with pytest.raises(ConfigError):
        load_policy(write_policy(tmp_path, content))


def test_evaluate_allows_matching_tool(tmp_path: Path) -> None:
    engine = PolicyPermissionEngine(load_policy(write_policy(tmp_path, VALID_POLICY)))
    verdict = engine.evaluate(agent="reader", tool="search_papers", arguments={})
    assert verdict.decision is PermissionDecision.ALLOW
    assert verdict.rule_id != ""


def test_evaluate_defaults_to_deny_without_match(tmp_path: Path) -> None:
    engine = PolicyPermissionEngine(load_policy(write_policy(tmp_path, VALID_POLICY)))
    verdict = engine.evaluate(agent="reader", tool="delete_data", arguments={})
    assert verdict.decision is PermissionDecision.DENY
    assert verdict.rule_id is None


def test_evaluate_matches_path_glob(tmp_path: Path) -> None:
    engine = PolicyPermissionEngine(load_policy(write_policy(tmp_path, VALID_POLICY)))
    allowed = engine.evaluate(agent="reader", tool="read_file", arguments={"path": "data/papers/P-001.md"})
    assert allowed.decision is PermissionDecision.ALLOW


def test_evaluate_rejects_path_outside_glob(tmp_path: Path) -> None:
    engine = PolicyPermissionEngine(load_policy(write_policy(tmp_path, VALID_POLICY)))
    verdict = engine.evaluate(agent="reader", tool="read_file", arguments={"path": "/etc/passwd"})
    assert verdict.decision is PermissionDecision.DENY


def test_evaluate_rule_with_path_does_not_match_without_path_argument(tmp_path: Path) -> None:
    engine = PolicyPermissionEngine(load_policy(write_policy(tmp_path, VALID_POLICY)))
    verdict = engine.evaluate(agent="reader", tool="read_file", arguments={})
    assert verdict.decision is PermissionDecision.DENY


def test_evaluate_first_matching_rule_wins(tmp_path: Path) -> None:
    content = """roles:
  reader:
    default: allow
    rules:
      - tool: delete_data
        decision: deny
      - tool: delete_data
        decision: allow
"""
    engine = PolicyPermissionEngine(load_policy(write_policy(tmp_path, content)))
    verdict = engine.evaluate(agent="reader", tool="delete_data", arguments={})
    assert verdict.decision is PermissionDecision.DENY


def test_evaluate_unknown_role_is_denied(tmp_path: Path) -> None:
    engine = PolicyPermissionEngine(load_policy(write_policy(tmp_path, VALID_POLICY)))
    verdict = engine.evaluate(agent="unknown", tool="search_papers", arguments={})
    assert verdict.decision is PermissionDecision.DENY


def test_evaluate_confirm_rule(tmp_path: Path) -> None:
    engine = PolicyPermissionEngine(load_policy(write_policy(tmp_path, VALID_POLICY)))
    verdict = engine.evaluate(agent="reader", tool="send_email", arguments={})
    assert verdict.decision is PermissionDecision.CONFIRM
