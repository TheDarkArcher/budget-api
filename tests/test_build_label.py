"""Tests for the build label script."""

import os
import subprocess
from pathlib import Path

import pytest

from build_label import build_label

# ============================
# |   Helpers and fixtures   |
# ============================


def git_cmd(repo: Path, *args: str) -> str:
    # Fixed git arguments from these tests, never user input; git from PATH.
    result = subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def commit(repo: Path, message: str) -> None:
    git_cmd(repo, "commit", "--allow-empty", "-m", message)


def short_sha(repo: Path) -> str:
    return git_cmd(repo, "rev-parse", "--short=7", "HEAD")


def tag_release(repo: Path, version: str) -> None:
    """Tag the head commit as the release of ``version``."""
    git_cmd(repo, "tag", "-a", f"v{version}", "-m", f"Release {version}")


def expected_label(
    repo: Path, commits: int, *, version: str = "1.2.0", dirty: bool = False
) -> str:
    """The dev label for the head commit, ``commits`` after the last release tag."""
    label = f"{version}-dev.{commits}+{short_sha(repo)}"
    return f"{label}.dirty" if dirty else label


@pytest.fixture(autouse=True)
def isolated_git(monkeypatch: pytest.MonkeyPatch) -> None:
    # Ignore the developer's git config, e.g. commit signing.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.com")
    # Set when run from a git hook; they would point git at the real repo.
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git_cmd(tmp_path, "init", "--quiet")
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "1.2.0"\n')
    git_cmd(tmp_path, "add", "pyproject.toml")
    commit(tmp_path, "First")
    return tmp_path


# =====================
# |   Commit counts   |
# =====================


def test_counts_every_commit_when_there_is_no_release_tag(repo: Path) -> None:
    """DESIGN.md Versioning: N counts from the last release tag, or from the first
    commit if there is none.
    """
    commit(repo, "Second")
    assert build_label(repo) == expected_label(repo, 2)


def test_counts_commits_since_the_last_release_tag(repo: Path) -> None:
    """DESIGN.md Versioning: a commit on main is labelled X.Y.Z-dev.N+SHA, where N is
    the number of commits since the last release tag.
    """
    tag_release(repo, "1.1.0")
    commit(repo, "Second")
    commit(repo, "Third")
    assert build_label(repo) == expected_label(repo, 2)


def test_counts_from_the_most_recent_of_several_release_tags(repo: Path) -> None:
    """DESIGN.md Versioning: a commit on main is labelled X.Y.Z-dev.N+SHA, where N is
    the number of commits since the last release tag.
    """
    tag_release(repo, "1.0.0")
    commit(repo, "Second")
    tag_release(repo, "1.1.0")
    commit(repo, "Third")
    assert build_label(repo) == expected_label(repo, 1)


def test_counts_commits_since_a_release_candidate_tag(repo: Path) -> None:
    """DESIGN.md Versioning: N counts from the last release tag, vX.Y.Z-rc.N tags
    included.
    """
    tag_release(repo, "1.2.0-rc.1")
    commit(repo, "Second")
    commit(repo, "Third")
    assert build_label(repo) == expected_label(repo, 2)


def test_counts_zero_commits_on_a_release_tag(repo: Path) -> None:
    """DESIGN.md Versioning: a commit on main is labelled X.Y.Z-dev.N+SHA, where N is
    the number of commits since the last release tag.
    """
    tag_release(repo, "1.1.0")
    assert build_label(repo) == expected_label(repo, 0)


@pytest.mark.parametrize("tag", ["experiment", "vnext"])
def test_ignores_tags_that_are_not_releases(repo: Path, tag: str) -> None:
    """DESIGN.md Versioning: N counts commits since the last release tag, vX.Y.Z or
    vX.Y.Z-rc.N.
    """
    git_cmd(repo, "tag", tag)
    commit(repo, "Second")
    assert build_label(repo) == expected_label(repo, 2)


# ====================
# |   Working tree   |
# ====================


def test_marks_uncommitted_changes_as_dirty(repo: Path) -> None:
    """DESIGN.md Versioning: a build from a working tree with uncommitted changes adds
    .dirty to the dev label.
    """
    with (repo / "pyproject.toml").open("a") as pyproject:
        pyproject.write("# edited\n")
    assert build_label(repo) == expected_label(repo, 1, dirty=True)


def test_marks_untracked_files_as_dirty(repo: Path) -> None:
    """DESIGN.md Versioning: a build from a working tree with untracked changes adds
    .dirty to the dev label.
    """
    (repo / "notes.txt").write_text("Untracked\n")
    assert build_label(repo) == expected_label(repo, 1, dirty=True)


def test_reads_the_version_from_the_working_tree(repo: Path) -> None:
    """DESIGN.md Versioning: the dev label uses the version in the working tree's
    pyproject.toml.
    """
    (repo / "pyproject.toml").write_text('[project]\nversion = "1.3.0"\n')
    assert build_label(repo) == expected_label(repo, 1, version="1.3.0", dirty=True)
