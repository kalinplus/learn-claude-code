#!/usr/bin/env python3
"""Acceptance tests for run_read / run_write in code.py (rebuild s02)."""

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
    (wd / "sub" / "a.txt").write_text("line1\nline2\nline3\nline4\nline5\n")
    monkeypatch.setattr(mod, "WORKDIR", wd)
    return wd


# ---- run_read: normal cases ----

def test_read_existing_file(workdir):
    result = mod.run_read("sub/a.txt")
    assert result == "line1\nline2\nline3\nline4\nline5\n"


def test_read_with_limit_truncates(workdir):
    result = mod.run_read("sub/a.txt", limit=2)
    lines = result.splitlines()
    assert lines[0] == "line1"
    assert lines[1] == "line2"
    assert "line3" not in result
    # truncation marker mentions the remaining line count
    assert "more lines" in result
    assert "3" in lines[-1]


# ---- run_write: normal cases ----

def test_write_new_file(workdir):
    result = mod.run_write("out.txt", "hello world")
    assert (workdir / "out.txt").read_text() == "hello world"
    assert "11" in result  # bytes written
    assert "out.txt" in result
    assert not result.startswith("Error")


def test_write_creates_parent_dirs(workdir):
    result = mod.run_write("deep/nested/dir/file.txt", "nested content")
    assert (workdir / "deep" / "nested" / "dir" / "file.txt").read_text() == "nested content"
    assert not result.startswith("Error")


# ---- run_read: exception cases (handlers return "Error: ...", never raise) ----

def test_read_nonexistent_file_returns_error(workdir):
    result = mod.run_read("nope.txt")
    assert isinstance(result, str)
    assert result.startswith("Error:")


def test_read_escape_path_returns_error(workdir):
    result = mod.run_read("../escape.txt")
    assert isinstance(result, str)
    assert result.startswith("Error:")


# ---- run_write: exception cases ----

def test_write_escape_path_returns_error(workdir, tmp_path):
    result = mod.run_write("../escape.txt", "should not land")
    assert isinstance(result, str)
    assert result.startswith("Error:")
    # nothing written outside WORKDIR
    assert not (tmp_path / "escape.txt").exists()


# ---- run_edit: normal cases ----

def test_edit_replaces_first_occurrence_only(workdir):
    target = workdir / "dup.txt"
    target.write_text("foo bar\nfoo baz\n")
    result = mod.run_edit("dup.txt", "foo", "qux")
    assert not result.startswith("Error")
    assert "dup.txt" in result  # confirmation mentions the path
    # only the first occurrence replaced; the second survives
    assert target.read_text() == "qux bar\nfoo baz\n"


# ---- run_edit: exception cases ----

def test_edit_old_text_not_found_returns_error(workdir):
    target = workdir / "nomatch.txt"
    original = "some content\n"
    target.write_text(original)
    result = mod.run_edit("nomatch.txt", "absent text", "replacement")
    assert isinstance(result, str)
    assert result.startswith("Error:")
    assert "text not found" in result
    # file left unchanged
    assert target.read_text() == original


def test_edit_nonexistent_file_returns_error(workdir):
    result = mod.run_edit("nope.txt", "a", "b")
    assert isinstance(result, str)
    assert result.startswith("Error:")


def test_edit_escape_path_returns_error(workdir, tmp_path):
    result = mod.run_edit("../escape.txt", "a", "b")
    assert isinstance(result, str)
    assert result.startswith("Error:")
    assert not (tmp_path / "escape.txt").exists()


# ---- run_glob: normal cases ----

@pytest.fixture
def glob_workdir(workdir):
    (workdir / "a.py").write_text("")
    (workdir / "b.py").write_text("")
    (workdir / "sub" / "c.py").write_text("")
    return workdir


def test_glob_top_level_pattern(glob_workdir):
    result = mod.run_glob("*.py")
    lines = result.splitlines()
    assert len(lines) == 2
    assert any(line.endswith("a.py") for line in lines)
    assert any(line.endswith("b.py") for line in lines)
    assert "c.py" not in result  # subdirectory not matched without **


def test_glob_recursive_pattern(glob_workdir):
    result = mod.run_glob("**/*.py")
    lines = result.splitlines()
    assert len(lines) == 3
    assert any(line.endswith("a.py") for line in lines)
    assert any(line.endswith("b.py") for line in lines)
    assert any(line.endswith(os.path.join("sub", "c.py")) for line in lines)


def test_glob_no_matches(glob_workdir):
    result = mod.run_glob("*.rs")
    assert result == "(no matches)"


def test_glob_excludes_symlink_escape(glob_workdir):
    # /etc/hosts exists on macOS/Linux and resolves outside WORKDIR
    (glob_workdir / "link.py").symlink_to("/etc/hosts")
    result = mod.run_glob("*.py")
    assert "link.py" not in result
    assert "a.py" in result
