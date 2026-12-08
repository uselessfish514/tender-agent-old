"""A failed task must say where it broke, not just repeat the exception text."""

from __future__ import annotations

from app.services.task_manager import _error_location


def test_error_location_points_at_the_project_frame():
    code = compile("raise ValueError('not enough values to unpack')", "/srv/app/agents/demo.py", "exec")
    try:
        exec(code)  # noqa: S102 - the snippet only raises
    except ValueError as exc:
        message = _error_location(exc)
    assert message == "ValueError at agents/demo.py:1: not enough values to unpack"


def test_error_location_falls_back_without_project_frame():
    try:
        raise ValueError("plain failure")
    except ValueError as exc:
        message = _error_location(exc)
    assert message == "ValueError: plain failure"
