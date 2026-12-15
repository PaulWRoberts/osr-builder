"""Runs the front end's pure-function unit tests (node:test, no dependencies)."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent


def test_frontend_unit_tests_pass():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    tests = sorted(str(p) for p in (ROOT / "frontend" / "tests").glob("*.test.js"))
    assert tests, "no frontend unit tests found"
    result = subprocess.run([node, "--test", *tests], cwd=ROOT, capture_output=True,
                            text=True, encoding="utf-8")
    assert result.returncode == 0, result.stdout + result.stderr
