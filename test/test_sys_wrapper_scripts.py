#!/usr/bin/env python3
"""
System tests of the build_docs and build_docs_to_publish wrapper scripts.

These scripts are supposed to be callable from any directory: they should
`cd` to the directory containing the script, while still resolving relative
paths given on the command line relative to the directory the user invoked
them from.
"""

import os
import shutil
import subprocess

import pytest

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")


REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir))


def _write_executable(path, contents):
    """Write `contents` to `path` and make it executable."""
    path.write_text(contents, encoding="utf-8")
    path.chmod(0o755)


def _make_fake_doc_builder_tree(tmp_path):
    """Create a fake doc-builder checkout and a fake `make`.

    Returns (doc_builder_dir, bin_dir), where bin_dir contains a fake `make`
    that should be prepended to PATH.
    """
    doc_builder_dir = tmp_path / "docbuilder"
    (doc_builder_dir / "tools").mkdir(parents=True)
    (doc_builder_dir / "source").mkdir()
    (doc_builder_dir / "_static").mkdir()
    (doc_builder_dir / "_templates").mkdir()
    (doc_builder_dir / "conf.py").write_text("", encoding="utf-8")
    (doc_builder_dir / "substitutions.py").write_text("", encoding="utf-8")

    # Copy the wrapper scripts under test.
    shutil.copy(os.path.join(REPO_ROOT, "build_docs"), doc_builder_dir / "build_docs")
    shutil.copy(
        os.path.join(REPO_ROOT, "build_docs_to_publish"),
        doc_builder_dir / "build_docs_to_publish",
    )

    # Fake `make`: record where it ran from and succeed.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_executable(
        bin_dir / "make",
        """#!/bin/bash
echo MAKE_CWD_BASENAME=$(basename "$PWD") >> "$LOG_FILE"
exit 0
""",
    )

    # Fake tools/build_docs.py and tools/build_docs_to_publish.py: record where
    # they ran from and the arguments they received.
    for tool in ("build_docs", "build_docs_to_publish"):
        _write_executable(
            doc_builder_dir / "tools" / f"{tool}.py",
            """#!/bin/bash
{
  echo TOOL_CWD_BASENAME=$(basename "$PWD")
  for a in "$@"; do
    echo ARG:$a
  done
} >> "$LOG_FILE"
exit 0
""",
        )

    return doc_builder_dir, bin_dir


def _run_wrapper(tmp_path, doc_builder_dir, bin_dir, wrapper_name, args):
    """Run a wrapper script from a directory other than its own."""
    invoke_dir = tmp_path / "invoke_elsewhere"
    invoke_dir.mkdir()
    log_path = tmp_path / "log.txt"
    env = os.environ.copy()
    env["LOG_FILE"] = log_path.as_posix()
    env["PATH"] = bin_dir.as_posix() + os.pathsep + env.get("PATH", "")
    script = (doc_builder_dir / wrapper_name).as_posix()
    result = subprocess.run(
        ["bash", script] + args,
        cwd=str(invoke_dir),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return result, log_path


def _read_log(log_path):
    return log_path.read_text(encoding="utf-8").splitlines()


class TestWrapperScripts:
    """Tests of the build_docs and build_docs_to_publish wrapper scripts."""

    def test_build_docs_runs_from_script_dir(self, tmp_path):
        """build_docs should work when called from another directory."""
        doc_builder_dir, bin_dir = _make_fake_doc_builder_tree(tmp_path)

        result, log_path = _run_wrapper(
            tmp_path,
            doc_builder_dir,
            bin_dir,
            "build_docs",
            ["-r", "_build", "-v", "latest"],
        )

        assert result.returncode == 0, result.stderr
        log = _read_log(log_path)

        # make and the tool should have run from the script's directory...
        assert "MAKE_CWD_BASENAME=docbuilder" in log
        assert "TOOL_CWD_BASENAME=docbuilder" in log

        # ...and the relative -r path should have been resolved relative to
        # the invocation directory (invoke_elsewhere), then made absolute.
        args = [line[4:] for line in log if line.startswith("ARG:")]
        repo_root_index = args.index("-r")
        repo_root = args[repo_root_index + 1]
        assert repo_root.startswith("/")
        assert repo_root.endswith("invoke_elsewhere/_build")

        # Non-path arguments should be untouched.
        assert args[-2:] == ["-v", "latest"]

    def test_build_docs_to_publish_runs_from_script_dir(self, tmp_path):
        """build_docs_to_publish should work when called from another directory."""
        doc_builder_dir, bin_dir = _make_fake_doc_builder_tree(tmp_path)

        result, log_path = _run_wrapper(
            tmp_path,
            doc_builder_dir,
            bin_dir,
            "build_docs_to_publish",
            [
                "--repo-root",
                "_build",
                "--publish-dir",
                "_publish",
                "--site-root",
                "https://example.com",
            ],
        )

        assert result.returncode == 0, result.stderr
        log = _read_log(log_path)

        assert "MAKE_CWD_BASENAME=docbuilder" in log
        assert "TOOL_CWD_BASENAME=docbuilder" in log

        args = [line[4:] for line in log if line.startswith("ARG:")]
        repo_root = args[args.index("--repo-root") + 1]
        publish_dir = args[args.index("--publish-dir") + 1]
        assert repo_root.startswith("/")
        assert repo_root.endswith("invoke_elsewhere/_build")
        assert publish_dir.startswith("/")
        assert publish_dir.endswith("invoke_elsewhere/_publish")

        # --site-root is a URL, so it should be left alone.
        site_root = args[args.index("--site-root") + 1]
        assert site_root == "https://example.com"
