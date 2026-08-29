#!/usr/bin/env python3
"""Acceptance tests for rebuild/s06_subagent/code.py — offline, API is faked.

Expected interface of the module under test:
    run_subagent(prompt: str) -> str  -- task handler; hard turn cap 30
    SUB_SYSTEM                        -- subagent system prompt
    SUB_TOOLS / SUB_HANDLERS          -- subagent set, excludes "task"
    TOOLS / TOOL_HANDLERS             -- parent set, includes "task"
    agent_loop(messages)              -- parent loop, signature unchanged
    HOOKS                             -- subagent dispatch passes PreToolUse
"""

import importlib.util
import os
import sys
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("MODEL_ID", "test-model")
os.environ.setdefault("ANTHROPIC_API_KEY", "test-key")

CODE_PATH = Path(__file__).resolve().parent / "code.py"
spec = importlib.util.spec_from_file_location("s06_code", CODE_PATH)
mod = importlib.util.module_from_spec(spec)
sys.modules["s06_code"] = mod
spec.loader.exec_module(mod)


def text_block(text):
    return SimpleNamespace(type="text", text=text)


def tool_block(name, input, i=0):
    return SimpleNamespace(type="tool_use", id=f"toolu_{i}", name=name, input=input)


def end_turn(text="done"):
    return SimpleNamespace(stop_reason="end_turn", content=[text_block(text)])


def tool_round(*blocks):
    return SimpleNamespace(stop_reason="tool_use", content=list(blocks))


def fake_create(responses, calls):
    """Pop scripted responses in order; record every create() call's kwargs.

    messages is snapshotted per call — the implementation keeps mutating the
    same list across turns, and the real API serializes at call time.
    Parent loop and subagent loop share one queue — execution is sequential,
    so the order responses are consumed is deterministic.
    """
    def create(**kwargs):
        snapshot = {**kwargs, "messages": [dict(m) for m in kwargs["messages"]]}
        calls.append(snapshot)
        return responses.pop(0)
    return create


def tool_result_batches(messages):
    return [
        m["content"] for m in messages
        if m["role"] == "user" and isinstance(m["content"], list)
    ]


# ---- registration: who may call task ----

def test_task_registered_for_parent():
    assert "task" in mod.TOOL_HANDLERS
    assert "task" in {t["name"] for t in mod.TOOLS}


def test_subagent_cannot_delegate():
    """No task in the subagent's tool set — no infinite delegation."""
    assert "task" not in {t["name"] for t in mod.SUB_TOOLS}
    assert "task" not in mod.SUB_HANDLERS


# ---- run_subagent in isolation ----

def test_subagent_fresh_context_and_final_text():
    """First create() call inside run_subagent must carry ONLY the prompt —
    not the parent's history. Return value is the final text."""
    calls = []
    mod.client.messages.create = fake_create([end_turn("the answer")], calls)
    result = mod.run_subagent("explore the repo")
    assert result == "the answer"
    assert len(calls) == 1
    assert calls[0]["messages"] == [{"role": "user", "content": "explore the repo"}]
    assert calls[0]["system"] == mod.SUB_SYSTEM
    assert "task" not in {t["name"] for t in calls[0]["tools"]}


def test_subagent_runs_own_tool_round():
    """A tool_use round inside the subagent: tool runs, tool_result goes into
    the SUBAGENT's message list, loop continues to a final text."""
    calls = []
    responses = [
        tool_round(tool_block("glob", {"pattern": "*.md"})),
        end_turn("found 3 files"),
    ]
    mod.client.messages.create = fake_create(responses, calls)
    result = mod.run_subagent("count markdown files")
    assert result == "found 3 files"
    assert len(calls) == 2
    sub_messages = calls[1]["messages"]
    assert sub_messages[-2]["role"] == "assistant"
    assert sub_messages[-1]["role"] == "user"
    batch = sub_messages[-1]["content"]
    assert batch[0]["type"] == "tool_result"
    assert batch[0]["tool_use_id"] == "toolu_0"


def test_subagent_tools_pass_through_pretooluse_hooks():
    """The subagent shares the parent's dispatch path: a PreToolUse hook that
    denies a tool must block it inside the subagent too (and the deny reason
    becomes the tool_result content — pairing rule holds)."""
    calls = []
    deny = lambda block: "denied by test" if block.name == "glob" else None
    mod.HOOKS["PreToolUse"].append(deny)
    try:
        responses = [
            tool_round(tool_block("glob", {"pattern": "*x*"})),
            end_turn("could not glob"),
        ]
        mod.client.messages.create = fake_create(responses, calls)
        result = mod.run_subagent("try to glob")
    finally:
        mod.HOOKS["PreToolUse"].remove(deny)
    assert result == "could not glob"
    batch = calls[1]["messages"][-1]["content"]
    assert batch[0]["content"] == "denied by test"


def test_subagent_hard_turn_cap():
    """Never-ending tool_use: the subagent must stop after 30 turns and still
    RETURN a string (the parent's tool_result pairing is not negotiable)."""
    calls = []
    responses = [tool_round(tool_block("glob", {"pattern": "*.py"}))
                 for _ in range(40)]
    mod.client.messages.create = fake_create(responses, calls)
    result = mod.run_subagent("never ends")
    assert len(calls) == 30
    assert isinstance(result, str) and result


# ---- parent <-> subagent roundtrip ----

def test_parent_task_roundtrip():
    """Parent calls task -> subagent runs on fresh context -> ONLY the final
    text lands in the parent's messages as the tool_result content."""
    calls = []
    responses = [
        tool_round(tool_block("task", {"prompt": "sub job"})),  # parent round 1
        end_turn("sub final"),                                   # subagent
        end_turn("parent final"),                                # parent round 2
    ]
    mod.client.messages.create = fake_create(responses, calls)
    messages = []
    mod.agent_loop(messages)
    # the subagent saw only its own prompt
    assert calls[1]["messages"] == [{"role": "user", "content": "sub job"}]
    batches = tool_result_batches(messages)
    assert len(batches) == 1
    assert batches[0][0]["type"] == "tool_result"
    assert batches[0][0]["tool_use_id"] == "toolu_0"
    assert batches[0][0]["content"] == "sub final"
