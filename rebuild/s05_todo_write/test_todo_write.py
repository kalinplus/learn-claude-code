#!/usr/bin/env python3
"""Acceptance tests for rebuild/s05_todo_write/code.py — offline, API is faked.

Expected interface of the module under test:
    TODO            module-level TodoManager instance, exposes .items
    run_todo_write  handler; returns rendered list or "Error: ..."
    agent_loop      reminder injection observable in appended messages
    TOOLS / TOOL_HANDLERS / client   as in previous chapters
"""

import importlib.util
import os
import sys
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("MODEL_ID", "test-model")
os.environ.setdefault("ANTHROPIC_API_KEY", "test-key")

CODE_PATH = Path(__file__).resolve().parent / "code.py"
spec = importlib.util.spec_from_file_location("s05_code", CODE_PATH)
mod = importlib.util.module_from_spec(spec)
sys.modules["s05_code"] = mod
spec.loader.exec_module(mod)

REMINDER = {"type": "text", "text": "<reminder>Update your todos.</reminder>"}


def fresh_todo():
    """Reset module-level todo state between tests (list AND reminder counter)."""
    mod.TODO.items = []
    mod.rounds_since_todo = 0


def make_round(names):
    """One fake assistant response: a tool_use round calling the given tools."""
    return SimpleNamespace(
        stop_reason="tool_use",
        content=[
            SimpleNamespace(
                type="tool_use",
                id=f"toolu_{i}",
                name=name,
                input=({"pattern": "*.py"} if name == "glob"
                       else {"todos": [{"content": "t", "status": "pending"}]}
                       if name == "todo_write" else {}),
            )
            for i, name in enumerate(names)
        ],
    )


END_TURN = SimpleNamespace(stop_reason="end_turn", content=[])


def run_loop(rounds):
    """Drive agent_loop through fake responses; return the tool_result batches."""
    responses = list(rounds) + [END_TURN]
    mod.client.messages.create = lambda **kwargs: responses.pop(0)
    messages = []
    mod.agent_loop(messages)
    return [
        m["content"] for m in messages
        if m["role"] == "user" and isinstance(m["content"], list)
    ]


def reminders_in(batch):
    return [item for item in batch if item.get("type") == "text"]


# ---- tool registration ----

def test_todo_write_registered():
    assert "todo_write" in mod.TOOL_HANDLERS
    assert "todo_write" in {t["name"] for t in mod.TOOLS}


# ---- TodoManager: render ----

def test_renders_markers_and_progress():
    fresh_todo()
    result = mod.run_todo_write([
        {"content": "inspect repo", "status": "completed"},
        {"content": "write tests", "status": "in_progress"},
        {"content": "deploy", "status": "pending"},
    ])
    assert "[x] inspect repo" in result
    assert "[>] write tests" in result
    assert "[ ] deploy" in result
    assert "(1/3 completed)" in result


# ---- TodoManager: validation ----

def test_rejects_invalid_without_replacing_state():
    fresh_todo()
    mod.run_todo_write([{"content": "keep this", "status": "pending"}])
    invalid_updates = [
        [{"content": "", "status": "pending"}],                       # empty content
        [{"content": "a", "status": "in_progress"},
         {"content": "b", "status": "in_progress"}],                  # two in_progress
        [{"content": "x", "status": "doing"}],                        # bad status
        [{"content": f"task {i}", "status": "pending"}
         for i in range(21)],                                         # too many items
    ]
    for update in invalid_updates:
        result = mod.run_todo_write(update)
        assert "Error:" in result, f"expected rejection: {update}"
        assert mod.TODO.items == [{"content": "keep this", "status": "pending"}]


# ---- string input compatibility (no eval!) ----

def test_accepts_json_array_string():
    fresh_todo()
    result = mod.run_todo_write(
        '[{"content": "inspect repo", "status": "pending"}]'
    )
    assert "Error:" not in result
    assert mod.TODO.items == [{"content": "inspect repo", "status": "pending"}]


def test_accepts_python_list_repr_string():
    fresh_todo()
    result = mod.run_todo_write(
        "[{'content': 'write tests', 'status': 'in_progress'}]"
    )
    assert "Error:" not in result
    assert mod.TODO.items == [{"content": "write tests", "status": "in_progress"}]


def test_does_not_eval_string_input(tmp_path):
    fresh_todo()
    marker = tmp_path / "eval_was_executed"
    result = mod.run_todo_write(
        f"__import__('pathlib').Path({str(marker)!r}).write_text('bad')"
    )
    assert "Error:" in result
    assert not marker.exists()


# ---- reminder mechanism ----

def test_reminder_appended_once_on_third_round():
    fresh_todo()
    batches = run_loop([make_round(["glob"]) for _ in range(3)])
    assert len(batches) == 3
    assert reminders_in(batches[0]) == []
    assert reminders_in(batches[1]) == []
    assert reminders_in(batches[2]) == [REMINDER]


def test_reminder_fires_every_third_round_not_every_round():
    """After firing, the counter resets: rounds 4-5 are quiet, round 6 fires again."""
    fresh_todo()
    batches = run_loop([make_round(["glob"]) for _ in range(6)])
    assert [bool(reminders_in(b)) for b in batches] == [
        False, False, True, False, False, True,
    ]


def test_todo_write_resets_counter():
    fresh_todo()
    rounds = [
        make_round(["glob"]),          # counter 1
        make_round(["glob"]),          # counter 2
        make_round(["todo_write"]),    # reset to 0
        make_round(["glob"]),          # counter 1
        make_round(["glob"]),          # counter 2
    ]
    batches = run_loop(rounds)
    assert all(reminders_in(b) == [] for b in batches)


def test_reminder_block_pairs_with_tool_results():
    """The reminder rides on the same user message as that round's
    tool_result blocks -- not a separate message (s01 pairing rule)."""
    fresh_todo()
    batches = run_loop([make_round(["glob", "glob"]) for _ in range(3)])
    third = batches[2]
    assert sum(1 for i in third if i["type"] == "tool_result") == 2
    assert reminders_in(third) == [REMINDER]


def test_text_block_mixed_with_tool_use():
    """Real responses often mix text + tool_use blocks in one round.
    The reminder logic must not choke on a text block (no .name attribute)."""
    fresh_todo()
    mixed = SimpleNamespace(
        stop_reason="tool_use",
        content=[
            SimpleNamespace(type="text", text="Let me search."),
            SimpleNamespace(type="tool_use", id="toolu_0", name="glob",
                            input={"pattern": "*.py"}),
        ],
    )
    batches = run_loop([mixed])
    assert len(batches) == 1
    assert sum(1 for i in batches[0] if i["type"] == "tool_result") == 1
