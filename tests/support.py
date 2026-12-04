"""Shared helpers for the unit tests: paths, the scripts on sys.path, small git repositories in temp dirs."""
import sys

sys.dont_write_bytecode = True  # set before any script is imported: no __pycache__ under skills/

import json  # noqa: E402
import os  # noqa: E402
import subprocess  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(ROOT, "skills", "auto-agent-skill")
SCRIPTS = os.path.join(SKILL, "scripts")
LIB = os.path.join(ROOT, "lib")
INSTALL_SH = os.path.join(ROOT, "install.sh")

if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

# Child processes (the oracle, the commands it runs) must not write bytecode either.
CHILD_ENV = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")


def sh(args, cwd=None, env=None):
    return subprocess.run(list(args), cwd=cwd, capture_output=True, text=True, env=env or CHILD_ENV)


def git(repo, *args):
    done = sh(["git", "-C", repo, *args])
    if done.returncode:
        raise AssertionError(f"git {' '.join(args)} failed: {done.stderr}")
    return done.stdout.strip()


def write(repo, path, content):
    full = os.path.join(repo, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as handle:
        handle.write(content)


def new_repo(root, name, files):
    """A git repository at root/name with `files` committed. Returns (repo path, base sha)."""
    repo = os.path.join(root, name)
    os.makedirs(repo)
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "test@example.invalid")
    git(repo, "config", "user.name", "test")
    git(repo, "config", "commit.gpgsign", "false")
    for path, content in files.items():
        write(repo, path, content)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    return repo, git(repo, "rev-parse", "HEAD")


def commit(repo, files, message="head"):
    for path, content in files.items():
        write(repo, path, content)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def write_json(path, data):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle)
    return path
