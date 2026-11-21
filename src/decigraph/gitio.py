"""Thin wrapper around the git command line."""
from __future__ import annotations

import subprocess
from pathlib import Path


class GitError(Exception):
    """A git command failed or git is not available."""


def run(root: str | Path, *args: str, stdin: str | None = None, check: bool = True) -> str:
    try:
        done = subprocess.run(["git", "-C", str(root), *args], input=stdin, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=120)
    except FileNotFoundError:
        raise GitError("git is not installed or not on PATH") from None
    except subprocess.SubprocessError as error:
        raise GitError(f"git {' '.join(args[:2])} did not finish: {error}") from None
    if check and done.returncode != 0:
        raise GitError(done.stderr.strip() or f"git {' '.join(args[:2])} failed")
    return done.stdout


def run_bytes(root: str | Path, *args: str, stdin: bytes | None = None) -> bytes:
    try:
        done = subprocess.run(["git", "-C", str(root), *args], input=stdin, capture_output=True, timeout=120)
    except FileNotFoundError:
        raise GitError("git is not installed or not on PATH") from None
    if done.returncode != 0:
        raise GitError(done.stderr.decode("utf-8", "replace").strip() or f"git {' '.join(args[:2])} failed")
    return done.stdout


def repository_root(start: str | Path) -> Path | None:
    """The top folder of the Git repository containing "start", or None."""
    try:
        return Path(run(start, "rev-parse", "--show-toplevel").strip())
    except GitError:
        return None


def is_repository(root: str | Path) -> bool:
    return repository_root(root) is not None
