"""The publish workflow refuses a release whose tag does not match the version."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from types import ModuleType

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check_release_version.py"
WORKFLOW = ROOT / ".github" / "workflows" / "publish.yml"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_release_version", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _project(tmp_path: Path, version: str, init_version: str | None = None) -> Path:
    (tmp_path / "pyproject.toml").write_text(f'[project]\nname = "x"\nversion = "{version}"\n')
    package = tmp_path / "src" / "pyintellicenter"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(f'__version__ = "{init_version or version}"\n')
    return tmp_path


def test_current_version_tag_passes():
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    assert _load().main([f"v{version}", "--root", str(ROOT)]) == 0


@pytest.mark.parametrize(
    "tag", ["v0.5.0b1", "0.5.0b2", "v0.5.0b2-rc", "v0.5.0", "", "refs/tags/v0.5.0b2"]
)
def test_mismatched_tags_fail(tmp_path: Path, tag: str, capsys):
    root = _project(tmp_path, "0.5.0b2")
    assert _load().main([tag, "--root", str(root)]) == 1
    assert "does not match" in capsys.readouterr().err


def test_init_version_must_match_too(tmp_path: Path, capsys):
    root = _project(tmp_path, "0.5.0b2", init_version="0.5.0b1")
    assert _load().main(["v0.5.0b2", "--root", str(root)]) == 1
    assert "__version__" in capsys.readouterr().err


def test_dry_run_as_the_workflow_invokes_it(tmp_path: Path):
    """Run the script exactly as publish.yml does: a mismatch exits non-zero."""
    root = _project(tmp_path, "0.5.0b2")
    ok = subprocess.run(
        [sys.executable, str(SCRIPT), "v0.5.0b2", "--root", str(root)],
        capture_output=True,
        text=True,
        check=False,
    )
    bad = subprocess.run(
        [sys.executable, str(SCRIPT), "v9.9.9", "--root", str(root)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok.returncode == 0, ok.stderr
    assert bad.returncode == 1
    assert "v9.9.9" in bad.stderr


@pytest.mark.parametrize("tag", ["-h", "--help", "--he", "--root"])
def test_option_like_tags_fail_as_the_workflow_passes_them(tmp_path: Path, tag: str):
    """publish.yml passes the tag after ``--`` so it can never parse as an option."""
    root = _project(tmp_path, "0.5.0b2")
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), "--", tag],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1, result.stdout + result.stderr


def test_publish_workflow_checks_the_tag_before_building():
    text = WORKFLOW.read_text()
    check = text.index("scripts/check_release_version.py")
    assert check < text.index("python -m build")
    # The tag reaches the shell through the environment, not inline expansion.
    assert "RELEASE_TAG: ${{ github.event.release.tag_name }}" in text
    assert 'check_release_version.py -- "$RELEASE_TAG"' in text
