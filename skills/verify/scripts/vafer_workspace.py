"""Shared path policy for build and verification. Never edit project ignore rules."""
from pathlib import Path
import os
import re
import stat

FIX = "R1"  # the one correction after the branch review: it has records like a task, but is no task of the plan


def redirected(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0)
                                             & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def same_folder(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:  # a missing or unreadable folder is not the project
        return False


def output_dir(repo, run, *, standalone=False):
    """Validate the lexical path as well as the resolved path, before mkdir or log writes.

    The project root may be spelled another way (a link above it, a Windows short name); nothing below it may.
    Returns the path under the resolved root, so every spelling of a run gives the same one."""
    repo, run = Path(repo).resolve(), Path(run)
    if ".." in run.parts:
        raise ValueError("parent traversal in output path")
    run = run.absolute()
    # outermost match: a link inside the project that leads back to it stays below the root and is refused
    root = next((p for p in reversed(run.parents) if same_folder(p, repo)), None)
    if root is None:
        raise ValueError("output must be inside this project")
    parts = run.relative_to(root).parts
    run = repo.joinpath(*parts)
    if (len(parts) < 3 or parts[0] != ".vafer" or parts[1] not in (("verify", "build") if standalone else ("build",))
            or len(parts) > (4 if standalone else 3)
            or (len(parts) == 4 and parts[3] not in ("full", "targeted"))
            or any(not re.fullmatch(r"[\w][\w.-]*", p) or p.endswith(".") for p in parts[2:])):
        raise ValueError("use a dedicated .vafer/build/<run> folder")
    current = repo
    for part in parts:
        current /= part
        if redirected(current) or (current.exists() and not current.is_dir()):
            raise ValueError("output path contains a link, junction or file")
    if run.resolve() != run:
        raise ValueError("redirected output path")
    if run.exists():
        for path in [*run.iterdir(), *((run / "logs").glob("*") if not redirected(run / "logs") else ())]:
            if redirected(path) or (path.is_file() and path.stat().st_nlink > 1):
                raise ValueError("linked entry in output directory")
    return run


def output_names(scope=None, tasks=()):
    names = [".gitignore", "verify.json"]
    if scope:
        names.append(f"logs/{scope}.log")
    else:
        names += ["plan.md", "spec.md", "run.json", "ledger.jsonl", "suite.json", "review.json",
                  "review.previous.json", "debug.md", "diff.patch", "stat.txt", "events.jsonl",
                  "card.md", "removed.json", "removed.json.tmp", "pending.json", "pending.json.tmp",
                  "parked.index", "parked.index.lock", "logs/suite.log", "logs/suite-left/"]
        gate = ".log", "-removed.log", "-emptied.log", "-parked.patch", "-left/"
        for tid in dict.fromkeys(task["id"] for task in tasks if task["id"] != FIX):
            names += [f"logs/{tid}{suffix}" for suffix in (*gate, "-debug.md", "-review.json", "-red.log")]
        names += [f"logs/{FIX}{suffix}" for suffix in (*gate, "-notes.md")]
    return names


def check_fresh_build(run, tasks):
    """A new build may have a plan but owns no previous records, even when Git ignores them."""
    for name in output_names(tasks=tasks):
        if name not in (".gitignore", "plan.md", "spec.md") and (run / name).exists():
            raise ValueError(f"existing build output {name}, use a fresh run folder")
    if (run / "logs").exists() and not (run / "logs").is_dir():
        raise ValueError("logs must be a directory")


def prepare_output(run, scope=None, tasks=()):
    """Scope exclusions to named records produced by this run, never '*' or an entire tree."""
    run.mkdir(parents=True, exist_ok=True)
    ignore = run / ".gitignore"
    names = output_names(scope, tasks)
    if ignore.exists():
        lines = ignore.read_text(encoding="utf-8").splitlines()
        new = ["/" + name for name in names if "/" + name not in lines]
        if new and "/run.json" in lines:  # written by an older version, never a file of the user's
            with ignore.open("w", encoding="utf-8", newline="\n") as fh:
                fh.writelines(line + "\n" for line in lines + new)
        return
    with ignore.open("x", encoding="utf-8", newline="\n") as fh:
        fh.writelines("/" + name + "\n" for name in names)


def pending_inputs(repo, run, plan, spec):
    """Allow only the requested untracked plan and spec, never tracked edits."""
    return {p.relative_to(repo).as_posix() for p in (Path(plan).resolve(), Path(spec).resolve() if spec else None)
            if p and p.parent == run and p.name in ("plan.md", "spec.md")}
