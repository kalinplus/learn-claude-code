#!/usr/bin/env python3
"""Tests for rebuild/s03_s04_hooks/code.py — offline, API is faked."""

import importlib.util
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

os.environ.setdefault("MODEL_ID", "test-model")
os.environ.setdefault("ANTHROPIC_API_KEY", "test-key")

CODE_PATH = Path(__file__).resolve().parent / "code.py"
spec = importlib.util.spec_from_file_location("s03_s04_code", CODE_PATH)
mod = importlib.util.module_from_spec(spec)
sys.modules["s03_s04_code"] = mod
spec.loader.exec_module(mod)

WORKDIR = mod.WORKDIR


def make_block(name, input_dict, block_id="toolu_test"):
    return SimpleNamespace(type="tool_use", name=name, input=input_dict, id=block_id)


@pytest.fixture
def clean_hooks():
    """Snapshot and restore HOOKS so mechanics tests don't leak registrations."""
    snapshot = {k: list(v) for k, v in mod.HOOKS.items()}
    yield
    for k in mod.HOOKS:
        mod.HOOKS[k] = snapshot[k]


# ---- Layer 1: hook mechanics ----

def test_register_unknown_event_raises(clean_hooks):
    with pytest.raises(ValueError):
        mod.register_hook("PreTooUse", lambda b: None)  # typo must not be silent


def test_trigger_unknown_event_raises(clean_hooks):
    with pytest.raises(ValueError):
        mod.trigger_hooks("Stopp", [])


def test_trigger_empty_event_returns_none(clean_hooks):
    assert mod.trigger_hooks("UserPromptSubmit", "hello") is None


def test_trigger_all_none_returns_none(clean_hooks):
    mod.register_hook("Stop", lambda msgs: None)
    mod.register_hook("Stop", lambda msgs: None)
    assert mod.trigger_hooks("Stop", []) is None


def test_trigger_short_circuits_on_first_non_none(clean_hooks):
    calls = []
    mod.register_hook("Stop", lambda msgs: calls.append(1) or "first")
    mod.register_hook("Stop", lambda msgs: calls.append(2))
    assert mod.trigger_hooks("Stop", []) == "first"
    assert calls == [1]  # second callback never ran


def test_trigger_forwards_multiple_args(clean_hooks):
    received = []
    mod.register_hook("PostToolUse", lambda block, output: received.append((block, output)))
    block = make_block("bash", {"command": "ls"})
    mod.trigger_hooks("PostToolUse", block, "out")
    assert received == [(block, "out")]


# ---- Layer 2: check_permission three gates ----

def test_dangerous_command_auto_denies_without_asking():
    block = make_block("bash", {"command": "sudo rm x"})
    with patch("builtins.input", side_effect=AssertionError("must not ask")):
        result = mod.check_permission(block)
    assert result is not None  # auto-deny, no user prompt


def test_destructive_command_user_approves():
    block = make_block("bash", {"command": "rm old.txt"})
    with patch("builtins.input", return_value="y"):
        assert mod.check_permission(block) is None


def test_destructive_command_user_denies():
    block = make_block("bash", {"command": "rm old.txt"})
    with patch("builtins.input", return_value="N"):
        result = mod.check_permission(block)
    assert result is not None


def test_safe_bash_allowed():
    block = make_block("bash", {"command": "ls -la"})
    assert mod.check_permission(block) is None


def test_write_inside_workspace_relative_path_allowed():
    # Normal case: model writes to a relative path inside the workspace.
    block = make_block("write_file", {"path": "notes.txt", "content": "hi"})
    assert mod.check_permission(block) is None


def test_write_inside_workspace_absolute_path_allowed():
    block = make_block("write_file", {"path": str(WORKDIR / "notes.txt"), "content": "hi"})
    assert mod.check_permission(block) is None


def test_write_outside_workspace_denied():
    block = make_block("write_file", {"path": "/tmp/evil.txt", "content": "hi"})
    assert mod.check_permission(block) is not None


def test_glob_is_not_permission_checked():
    # Documents current behavior: glob escapes (e.g. "../*") are not gated.
    block = make_block("glob", {"pattern": "../*"})
    assert mod.check_permission(block) is None


# ---- Layer 3: end-to-end agent_loop with faked API ----

class FakeMessages:
    """Queue of fake responses; records calls."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0)


def run_loop(responses):
    mod.client = SimpleNamespace(messages=FakeMessages(responses))
    history = [{"role": "user", "content": "do it"}]
    mod.agent_loop(history)
    return history, mod.client.messages


def end_turn_response(text="done"):
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)],
                           stop_reason="end_turn")


def tool_use_response(*blocks):
    return SimpleNamespace(content=list(blocks), stop_reason="tool_use")


def tool_results_of(history):
    """All tool_result blocks across user messages."""
    return [b for m in history if m["role"] == "user" and isinstance(m["content"], list)
            for b in m["content"] if isinstance(b, dict) and b.get("type") == "tool_result"]


def test_denied_bash_never_executes_and_result_is_paired(tmp_path):
    sentinel = tmp_path / "should_not_exist.txt"
    bad = make_block("bash", {"command": f"sudo touch {sentinel}"}, "toolu_bad")
    history, fake = run_loop([tool_use_response(bad), end_turn_response()])

    results = tool_results_of(history)
    assert len(results) == 1
    assert results[0]["tool_use_id"] == "toolu_bad"      # pairing rule holds
    assert "sudo" in results[0]["content"] or "blocked" in results[0]["content"]
    assert not sentinel.exists()                          # handler never ran
    assert len(fake.calls) == 2                           # loop continued after deny


def test_user_approval_allows_execution(tmp_path):
    target = tmp_path / "victim.txt"
    target.write_text("bye")
    block = make_block("bash", {"command": f"rm {target}"}, "toolu_rm")
    with patch("builtins.input", return_value="y"):
        history, _ = run_loop([tool_use_response(block), end_turn_response()])

    assert not target.exists()                            # approved -> executed
    results = tool_results_of(history)
    assert results[0]["tool_use_id"] == "toolu_rm"


def test_user_rejection_skips_execution(tmp_path):
    target = tmp_path / "victim.txt"
    target.write_text("bye")
    block = make_block("bash", {"command": f"rm {target}"}, "toolu_rm")
    with patch("builtins.input", return_value="N"):
        history, _ = run_loop([tool_use_response(block), end_turn_response()])

    assert target.exists()                                # rejected -> not executed
    results = tool_results_of(history)
    assert results[0]["tool_use_id"] == "toolu_rm"


def test_blocked_and_allowed_blocks_both_get_results_in_one_user_message():
    denied = make_block("bash", {"command": "sudo halt"}, "toolu_deny")
    allowed = make_block("glob", {"pattern": "*.py"}, "toolu_ok")
    history, _ = run_loop([tool_use_response(denied, allowed), end_turn_response()])

    # one user message carrying both results, in block order
    user_msgs = [m for m in history if m["role"] == "user" and isinstance(m["content"], list)]
    assert len(user_msgs) == 1
    ids = [b["tool_use_id"] for b in user_msgs[0]["content"]]
    assert ids == ["toolu_deny", "toolu_ok"]


def test_end_turn_exits_immediately():
    history, fake = run_loop([end_turn_response("final answer")])
    assert len(fake.calls) == 1
    assert history[-1]["role"] == "assistant"
