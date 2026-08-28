#!/usr/bin/env python3
"""Acceptance tests for safe_path in code.py (rebuild s02)."""

import importlib.util
import os
from pathlib import Path

import pytest

os.environ.setdefault("ANTHROPIC_API_KEY", "test-key")
os.environ.setdefault("MODEL_ID", "test-model")

spec = importlib.util.spec_from_file_location("s02_code", Path(__file__).parent / "code.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    """Redirect module-level WORKDIR to an isolated tmp dir (resolved, like cwd)."""
    wd = tmp_path.resolve()
    (wd / "sub").mkdir()
    (wd / "sub" / "a.txt").write_text("hello")
    monkeypatch.setattr(mod, "WORKDIR", wd)
    return wd


def test_plain_relative_path(workdir):
    assert mod.safe_path("sub/a.txt") == workdir / "sub" / "a.txt"


def test_dot_prefix(workdir):
    assert mod.safe_path("./sub/a.txt") == workdir / "sub" / "a.txt"


def test_dotdot_that_stays_inside(workdir):
    # ".." that cancels itself out is legal
    assert mod.safe_path("sub/../sub/a.txt") == workdir / "sub" / "a.txt"


def test_dotdot_escape_rejected(workdir):
    with pytest.raises(ValueError):
        mod.safe_path("../escape.txt")


def test_nested_dotdot_escape_rejected(workdir):
    with pytest.raises(ValueError):
        mod.safe_path("sub/../../escape.txt")


def test_absolute_path_inside(workdir):
    assert mod.safe_path(str(workdir / "sub" / "a.txt")) == workdir / "sub" / "a.txt"


def test_absolute_path_outside_rejected(workdir):
    with pytest.raises(ValueError):
        mod.safe_path("/etc/passwd")


def test_nonexistent_path_inside_ok(workdir):
    # write targets don't exist yet; resolve must still work
    assert mod.safe_path("new.txt") == workdir / "new.txt"
