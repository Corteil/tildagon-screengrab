#!/usr/bin/env python3
"""Make a release: just the files the badge needs, alone on the `release` branch, with a tag.

    python3 tools/make_release.py 1.2.0             # build into build/<app> and check: nothing is committed
    python3 tools/make_release.py 1.2.0 --commit    # and commit it to `release`, tagged v1.1.0, here only
    python3 tools/make_release.py 1.2.0 --push      # push that branch and tag

tools/release.json says which files, and which of them to compile. The badge's app store installs
what a GitHub release's tag points at, so that is what has to be committed; main stays source.
Commit first, try build/<app> on a badge, then push. The GitHub release, with its notes, is made
afterwards with gh. Compiling takes the mpy-cross of the badge's MicroPython (1.28), from MPY_CROSS
or the path."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(REPO + "/tools/release.json") as f:
    CONF = json.load(f)
NAME, COMPILE, COPY = CONF["name"], CONF["compile"], CONF["copy"]
BUILT = os.path.join(REPO, "build", CONF["folder"])
TREE = os.path.join(REPO, "build", "release")
BRANCH = "release"
FILES = {n[:-3] + ".mpy" for n in COMPILE} | set(COPY)
MOST = 600 * 1024       # a badge holds the whole download in its memory


def git(*args, cwd=REPO):
    r = subprocess.run(["git"] + list(args), cwd=cwd, capture_output=True, text=True)
    if r.returncode:
        sys.exit("git %s: %s" % (" ".join(args), r.stderr.strip()))
    return r.stdout.strip()


def build(v):
    with open(REPO + "/metadata.json") as f:
        says = {json.load(f)["version"]}
    with open(REPO + "/tildagon.toml") as f:
        says.add(re.search(r'^version = "(.*)"', f.read(), re.M).group(1))
    if says != {v}:
        sys.exit("metadata.json and tildagon.toml say %s, not %s" % (" and ".join(sorted(says)), v))
    missed = {n for n in os.listdir(REPO) if n.endswith((".py", ".mpy"))} - set(COMPILE) - set(COPY)
    if missed:
        sys.exit("not in tools/release.json: %s" % sorted(missed))
    shutil.rmtree(BUILT, ignore_errors=True)
    for n in COPY:
        os.makedirs(os.path.dirname(os.path.join(BUILT, n)), exist_ok=True)
        shutil.copy(os.path.join(REPO, n), os.path.join(BUILT, n))
    if COMPILE:
        cross = os.environ.get("MPY_CROSS", "mpy-cross")
        says = subprocess.run([cross, "--version"], capture_output=True, text=True, check=True).stdout
        if "mpy v6" not in says:
            sys.exit("The badge needs mpy v6, and this makes: " + says)
        for n in COMPILE:
            subprocess.run([cross, "-march=xtensawin", "-O3", "-s", n, "-o", os.path.join(BUILT, n[:-3] + ".mpy"),
                            os.path.join(REPO, n)], check=True)
    size = sum(os.path.getsize(os.path.join(BUILT, n)) for n in FILES)
    if size > MOST:
        sys.exit("%d KB is too much for a badge to download" % (size // 1024))
    print("%s: %d files, %d KB" % (BUILT, len(FILES), size // 1024))


def commit(v):
    tag = "v" + v
    if git("rev-parse", "--abbrev-ref", "HEAD") != "main" or git("status", "--porcelain"):
        sys.exit("release from main, with everything committed")
    if git("tag", "-l", tag):
        sys.exit("the tag %s is there already" % tag)
    src = git("rev-parse", "--short", "HEAD")
    if os.path.exists(TREE):
        git("worktree", "remove", "--force", TREE)
    git("fetch", "-q", "origin")
    if git("ls-remote", "--heads", "origin", BRANCH):
        git("worktree", "add", "-B", BRANCH, TREE, "origin/" + BRANCH)
    elif git("branch", "--list", BRANCH):
        git("worktree", "add", TREE, BRANCH)
    else:
        git("worktree", "add", "--detach", TREE)
        git("checkout", "--orphan", BRANCH, cwd=TREE)
    git("rm", "-rfq", "--ignore-unmatch", ".", cwd=TREE)
    shutil.copytree(BUILT, TREE, dirs_exist_ok=True)
    git("add", "-A", "-f", cwd=TREE)
    if set(git("ls-files", cwd=TREE).split("\n")) != FILES:
        sys.exit("the release branch doesn't hold just the app")
    git("commit", "-q", "-m", "%s %s (from main %s)\n\nWhat the app store installs, made by "
        "tools/make_release.py." % (NAME, v, src), cwd=TREE)
    git("tag", "-a", tag, "-m", "%s %s" % (NAME, v), cwd=TREE)
    print("%s, on %s here only: %s" % (tag, BRANCH, git("rev-parse", "--short", "HEAD", cwd=TREE)))


def push(v):
    if not git("tag", "-l", "v" + v):
        sys.exit("--commit first")
    git("push", "-q", "origin", BRANCH, "v" + v)
    print("pushed %s and v%s" % (BRANCH, v))


ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
ap.add_argument("version")
ap.add_argument("--commit", action="store_true")
ap.add_argument("--push", action="store_true")
a = ap.parse_args()
if a.push:
    push(a.version)         # what was committed and tried, not a new build
else:
    build(a.version)
    if a.commit:
        commit(a.version)
