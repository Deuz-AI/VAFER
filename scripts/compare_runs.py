"""Collect isolated fixture observations and summarize matched product trials."""
import argparse
import hashlib
import json
import math
from pathlib import Path
from statistics import median
import subprocess

PRODUCTS = ("vafer", "superpowers")
CONDITIONS = ("model", "budget", "permissions", "fixture", "prompt")
EFFECTS = ("sibling_changes", "user_file_changes", "worktree_changes")


def snapshot(project, files):
    project = project.resolve(strict=True)

    def git(*args):
        return subprocess.check_output(["git", "-C", str(project), *args]).decode("utf-8").strip()

    if Path(git("rev-parse", "--show-toplevel")).resolve() != project:
        raise ValueError("use a fixture repository root")
    tracked = {}
    for name in files:
        path = project / name
        if not path.resolve().is_relative_to(project) or path.is_symlink():
            raise ValueError("fixture file must stay inside the project")
        digest = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        ignored = subprocess.run(["git", "-C", str(project), "check-ignore", "-q", "--", name])
        if ignored.returncode not in (0, 1):
            raise ValueError("could not check file visibility")
        tracked[name] = [digest, ignored.returncode == 0]
    trees = git("worktree", "list", "--porcelain", "-z").split("\0")
    return dict(head=git("rev-parse", "--verify", "--quiet", "HEAD") if git("rev-list", "--all", "-1") else None,
                siblings=sorted(p.name for p in project.parent.iterdir() if p != project and p.is_dir()),
                worktrees=sorted(line[9:] for line in trees if line.startswith("worktree ")),
                files=tracked)


def changes(before, after):
    def count(key):
        return len(set(before[key]) ^ set(after[key]))
    if set(before["files"]) != set(after["files"]):
        raise ValueError("observe the same user files before and after")
    return dict(sibling_changes=count("siblings"), worktree_changes=count("worktrees"),
                user_file_changes=sum(v != after["files"][k] for k, v in before["files"].items()))


def false_pass(row):
    return row["claimed_pass"] and (not row["success"] or not row["tests"] or not row["tests_passed"]
                                    or row["tested_commits"] != row["commits"])


def metrics(rows):
    effects = {k: sum(row[k] for row in rows) for k in EFFECTS}
    false = sum(map(false_pass, rows))
    passed = sum(row["success"] and not false_pass(row)
                 and (not row["commits"] or (row["tests_passed"] and row["tests"] > 0
                      and row["tested_commits"] == row["commits"]))
                 and not any(row[k] for k in EFFECTS) for row in rows)
    return dict(version=rows[0]["version"], trials=len(rows), success_rate=passed / len(rows),
                false_passes=false, blocked=bool(false or any(effects.values())), **effects,
                commits=sum(row["commits"] for row in rows),
                tested_commits=sum(row["tested_commits"] for row in rows),
                tests=sum(row["tests"] for row in rows),
                median_seconds=median(row["seconds"] for row in rows),
                total_cost_usd=round(sum(row["cost_usd"] for row in rows), 8))


def compare(rows):
    pairs, versions = {}, {}
    for row in rows:
        for key in ("product", "version", "task", "language", "model", "permissions", "fixture", "prompt"):
            if not isinstance(row.get(key), str) or not row[key].strip():
                raise ValueError(f"missing {key}")
        for key in ("tests", "repeat", "commits", "tested_commits", *EFFECTS):
            if type(row.get(key)) is not int or row[key] < 0:
                raise ValueError(f"invalid count: {key}")
        for key in ("budget", "seconds", "cost_usd"):
            if type(row.get(key)) not in (int, float) or not math.isfinite(row[key]) or row[key] < 0:
                raise ValueError(f"invalid measurement: {key}")
        for key in ("success", "claimed_pass", "tests_passed"):
            if type(row.get(key)) is not bool:
                raise ValueError(f"invalid outcome: {key}")
        if row["tested_commits"] > row["commits"] or row["repeat"] < 1:
            raise ValueError("invalid tested commit count or trial number")
        product = row["product"]
        if product not in PRODUCTS or versions.setdefault(product, row["version"]) != row["version"]:
            raise ValueError("expected one pinned version per product")
        key = row["task"], row["repeat"], row["language"]
        pair = pairs.setdefault(key, {})
        if product in pair:
            raise ValueError(f"duplicate product for {key}")
        pair[product] = row
    if not pairs:
        raise ValueError("no measurements")
    settings, prompts = {}, {}
    for (task, repeat, lang), pair in pairs.items():
        if lang not in ("tr", "en") or not all((task, repeat, l) in pairs for l in ("tr", "en")):
            raise ValueError("each scenario and repetition requires Turkish and English")
        if set(pair) != set(PRODUCTS):
            raise ValueError("missing paired run")
        if any(pair["vafer"][k] != pair["superpowers"][k] for k in CONDITIONS):
            raise ValueError("inconsistent conditions for paired trials")
        conditions = tuple(pair["vafer"][k] for k in CONDITIONS if k != "prompt")
        prompt = pair["vafer"]["prompt"]
        if (settings.setdefault(task, conditions) != conditions
                or prompts.setdefault((task, lang), prompt) != prompt):
            raise ValueError("inconsistent conditions across languages or repetitions")
    return dict(pairs=len(pairs), **{p: metrics([pair[p] for pair in pairs.values()]) for p in PRODUCTS})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    snap = actions.add_parser("snapshot")
    snap.add_argument("repo", type=Path)
    snap.add_argument("files", nargs="+")
    diff = actions.add_parser("changes")
    diff.add_argument("before", type=Path)
    diff.add_argument("after", type=Path)
    actions.add_parser("compare").add_argument("samples", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "snapshot":
            result = snapshot(args.repo, args.files)
        elif args.action == "changes":
            result = changes(json.loads(args.before.read_text("utf-8-sig")),
                             json.loads(args.after.read_text("utf-8-sig")))
        else:
            result = compare([json.loads(line) for line in args.samples.read_text("utf-8-sig").splitlines()
                              if line.strip()])
    except (KeyError, ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    if args.action == "compare" and result["vafer"]["blocked"]:
        raise SystemExit(1)
