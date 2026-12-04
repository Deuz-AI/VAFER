#!/usr/bin/env python
"""vafer_eval: run old, new and control briefs of one skill stage on a frozen fixture, then score the outputs.

Every command prints one JSON object on stdout. Exit 0 ok, 1 a check failed, 2 refused or bad input
(then the object is {"ok": false, "error": "..."}; a bad spec adds errors: [{name, detail}], one per problem).
  prep <spec> <run>  -> {ok, args, cells, est_agents, est_minutes}. args is what the Workflow call takes:
      {run, python, web, cells: [{id, effort, model}]}, model null when the arm names none; cells is the count;
      est_agents = cells (retries come on top). Error names: missing-field, unknown-metric-kind, too-few-arms,
      too-many-arms, too-many-cells, missing-brief, missing-fixture, fixture-too-large, bad-value.
      Copies the fixture to <run>/fixture/ (the clean copy) and to <run>/cells/c01 .. cNN, the arm of each cell
      drawn by a shuffle seeded from the spec file's hash. Writes <run>/cells.json {spec_file, spec_hash,
      fixture_hash, spec: the checked spec with absolute paths, cells: {c01: {arm, rep, task}}}, the helper
      <run>/mark.py and in every cell a TASK.md: the brief text, a blank line and the task line with {RUN} set to
      the cell path, or the task line alone for the control. Refuses a run whose cells were started.
  <run>/mark.py <cell> start|end  -> {ok, cell, start, end?}. <cell> is c01 or the cell path. Writes the UTC time
      as JSON {start, end?} to <cell>/.mark; a start on a cell started before first restores the cell from
      <run>/fixture/ and its task text, and clears end.
  score <run>  -> {ok, verdict, line, ...}: per-cell metrics, per-arm statistics and the verdict (next task).

Spec fields: name, fixture, task, arms [{name, brief?, effort?, model?}] (2-4, one control at most), reps (3-8,
default 5, arms x reps <= 24), outputs, metrics [{name, kind, role, better, ...}], compare [old, new], web.
Metric kinds and their fields: words, repeats, exists (file); count (file, regex); json (file, path, agg?);
minutes; cmd (cmd, value?). Paths in the spec resolve against the spec file's folder. Stdlib only.
"""
from __future__ import annotations

import argparse, hashlib, json, random, re, shutil, sys
from pathlib import Path

EFFORTS, MINUTES = ("low", "medium", "high"), {"low": 4, "medium": 8, "high": 15}
KINDS = {"words": ("file",), "count": ("file", "regex"), "repeats": ("file",), "json": ("file", "path"),
         "exists": ("file",), "minutes": (), "cmd": ("cmd",)}
AGGS = ("len", "distinct", "mean", "min", "max")
REQUIRED = ("name", "fixture", "task", "arms", "outputs", "metrics", "compare")
MAX_CELLS, MAX_FIXTURE = 24, 50 * 1024 * 1024
ARM_NAME = re.compile(r"[A-Za-z0-9_-]+")

MARK = r'''#!/usr/bin/env python
"""mark.py <cell> start|end: write the UTC time to <cell>/.mark. A repeated start resets the folder first."""
import datetime, json, shutil, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

def main(argv):
    if len(argv) != 2 or argv[1] not in ("start", "end"):
        print(json.dumps({"ok": False, "error": "usage: mark.py <cell> start|end"}))
        return 2
    cid = Path(argv[0]).name
    info = json.loads((HERE / "cells.json").read_text(encoding="utf-8"))["cells"].get(cid)
    if info is None:
        print(json.dumps({"ok": False, "error": "no such cell: " + cid}))
        return 2
    cell = HERE / "cells" / cid
    path = cell / ".mark"
    marks = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if argv[1] == "start":
        if marks.get("start"):  # a retry: put the folder back as it was handed out
            for entry in cell.iterdir():
                shutil.rmtree(entry) if entry.is_dir() and not entry.is_symlink() else entry.unlink()
            shutil.copytree(HERE / "fixture", cell, dirs_exist_ok=True)
            (cell / "TASK.md").write_bytes(info["task"].encode("utf-8"))
        marks = {"start": now}
    else:
        marks["end"] = now
    path.write_text(json.dumps(marks), encoding="utf-8")
    print(json.dumps({"ok": True, "cell": cid, **marks}))
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
'''

class Refuse(Exception):
    """A refusal or bad input: exit 2 with {"ok": false, "error": ...} and, for a bad spec, the errors list."""

    def __init__(self, message, errors=None):
        super().__init__(message)
        self.errors = errors

class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refuse(f"{self.prog}: {message}")

def read_text(path) -> str:
    return Path(path).read_bytes().decode("utf-8-sig", errors="replace")

def files_of(folder: Path) -> list:
    return sorted((p for p in folder.rglob("*") if p.is_file()), key=lambda p: p.relative_to(folder).as_posix())

def tree_hash(folder) -> str:
    """sha256 over each file's relative path and content hash, in path order."""
    folder, h = Path(folder), hashlib.sha256()
    for p in files_of(folder):
        h.update(f"{p.relative_to(folder).as_posix()}\0{hashlib.sha256(p.read_bytes()).hexdigest()}\n".encode())
    return h.hexdigest()

def check_metrics(metrics, bad) -> None:
    names = set()
    for i, m in enumerate(metrics if isinstance(metrics, list) else []):
        if not isinstance(m, dict):
            bad("bad-value", f"metrics[{i}] is not an object")
            continue
        for key in ("name", "kind", "role", "better"):
            if key not in m:
                bad("missing-field", f"no 'metrics[{i}].{key}'")
        if m.get("name") in names:
            bad("bad-value", f"metric name {m.get('name')} is used twice")
        names.add(m.get("name"))
        if "kind" in m and m["kind"] not in KINDS:
            bad("unknown-metric-kind", f"metrics[{i}].kind {m['kind']}; use one of {', '.join(KINDS)}")
        for key in KINDS.get(m.get("kind"), ()):
            if not m.get(key):
                bad("missing-field", f"no 'metrics[{i}].{key}' for kind {m['kind']}")
        if m.get("role", "target") not in ("target", "guard") or m.get("better", "higher") not in ("higher", "lower"):
            bad("bad-value", f"metrics[{i}]: role is target or guard, better is higher or lower")
        if m.get("kind") == "json" and m.get("agg", "len") not in AGGS:
            bad("bad-value", f"metrics[{i}].agg {m['agg']}; use one of {', '.join(AGGS)}")
        if m.get("kind") == "count" and m.get("regex"):
            try:
                re.compile(m["regex"])
            except re.error as exc:
                bad("bad-value", f"metrics[{i}].regex: {exc}")
    if isinstance(metrics, list) and metrics and not any(isinstance(m, dict) and m.get("role") == "target"
                                                         for m in metrics):
        bad("bad-value", "no metric has role target")

def read_spec(path) -> tuple:
    """The checked spec with absolute paths, the brief texts by arm, and the spec file's bytes; Refuse on problems."""
    path = Path(path).resolve()
    if not path.is_file():
        raise Refuse(f"spec not found: {path}")
    raw = path.read_bytes()
    try:
        spec = json.loads(raw.decode("utf-8-sig"))
    except ValueError as exc:
        raise Refuse(f"spec is not valid JSON: {exc}")
    if not isinstance(spec, dict):
        raise Refuse("spec is not a JSON object")
    errors, base, texts = [], path.parent, {}
    bad = lambda name, detail: errors.append({"name": name, "detail": detail})  # noqa: E731
    for key in REQUIRED:
        if spec.get(key) in (None, "", [], {}):
            bad("missing-field", f"no '{key}'")
    fixture = (base / str(spec.get("fixture", ""))).resolve()
    if spec.get("fixture"):
        if not fixture.is_dir():
            bad("missing-fixture", f"fixture folder not found: {fixture}")
        elif (size := sum(p.stat().st_size for p in files_of(fixture))) > MAX_FIXTURE:
            bad("fixture-too-large", f"fixture holds {size // 1048576} MB; the limit is 50 MB")
    if spec.get("task") and "{RUN}" not in str(spec["task"]):
        bad("bad-value", "the task line has no {RUN} to mark the cell folder")
    arms_in = spec.get("arms") if isinstance(spec.get("arms"), list) else []
    if arms_in and len(arms_in) < 2:
        bad("too-few-arms", f"{len(arms_in)} arm; give 2 to 4")
    if len(arms_in) > 4:
        bad("too-many-arms", f"{len(arms_in)} arms; give 2 to 4")
    arms = []
    for i, a in enumerate(arms_in):
        if not isinstance(a, dict) or not ARM_NAME.fullmatch(str(a.get("name", ""))):
            bad("bad-value", f"arms[{i}] needs a name of letters, digits, - or _")
            continue
        arm = {"name": a["name"], "brief": None, "effort": a.get("effort", "medium"), "model": a.get("model") or None}
        if arm["effort"] not in EFFORTS:
            bad("bad-value", f"arm {a['name']}: effort {arm['effort']}; use low, medium or high")
        if a.get("brief"):
            brief = (base / str(a["brief"])).resolve()
            if brief.is_file():
                arm["brief"], texts[a["name"]] = brief.as_posix(), read_text(brief).replace("\r\n", "\n").strip()
            else:
                bad("missing-brief", f"arm {a['name']}: brief not found: {brief}")
        arms.append(arm)
    names = [a["name"] for a in arms]
    if len(set(names)) < len(names):
        bad("bad-value", "two arms share a name")
    if sum(not (isinstance(a, dict) and a.get("brief")) for a in arms_in) > 1:
        bad("bad-value", "more than one arm has no brief; only the control goes without")
    reps = spec.get("reps", 5)
    if not isinstance(reps, int) or isinstance(reps, bool) or not 3 <= reps <= 8:
        bad("bad-value", f"reps {reps}; give 3 to 8")
    elif len(arms_in) <= 4 and len(arms_in) * reps > MAX_CELLS:
        bad("too-many-cells", f"{len(arms_in)} arms x {reps} reps = {len(arms_in) * reps} cells; the limit is 24")
    outputs = spec.get("outputs") if isinstance(spec.get("outputs"), list) else []
    if spec.get("outputs") and (not outputs or not all(
            isinstance(o, str) and o and not Path(o).is_absolute() and ".." not in Path(o).parts for o in outputs)):
        bad("bad-value", "outputs is a list of file paths relative to the cell")
    compare = spec.get("compare")
    if compare and names and not (isinstance(compare, list) and len(compare) == 2 and compare[0] != compare[1]
                                  and set(compare) <= set(names)):
        bad("bad-value", f"compare {compare}; name two different arms of {', '.join(names)}")
    check_metrics(spec.get("metrics"), bad)
    if not isinstance(spec.get("web", False), bool):
        bad("bad-value", "web is true or false")
    if errors:
        raise Refuse(f"the spec has {len(errors)} problem{'s' if len(errors) > 1 else ''}: "
                     + "; ".join(e["detail"] for e in errors), errors)
    checked = {"name": str(spec["name"]), "fixture": fixture.as_posix(), "task": str(spec["task"]), "arms": arms,
               "reps": reps, "outputs": outputs, "metrics": spec["metrics"], "compare": compare,
               "web": spec.get("web", False)}
    return checked, texts, raw

def load_cells(run) -> dict:
    path = Path(run) / "cells.json"
    if not path.is_file():
        raise Refuse(f"{path} missing; run prep first")
    return json.loads(read_text(path))

def cmd_prep(spec_path: Path, run: Path):
    spec, texts, raw = read_spec(spec_path)
    run = run.resolve()
    if any((run / "cells").glob("*/.mark")):
        raise Refuse(f"the cells in {run} were started; prep a new run folder")
    for sub in ("cells", "fixture"):
        shutil.rmtree(run / sub, ignore_errors=True)
    run.mkdir(parents=True, exist_ok=True)
    (run / ".gitignore").write_text("*\n", encoding="utf-8")  # keeps the run folder out of git
    shutil.copytree(spec["fixture"], run / "fixture")
    digest = hashlib.sha256(raw).hexdigest()
    slots = [(a["name"], rep) for a in spec["arms"] for rep in range(1, spec["reps"] + 1)]
    random.Random(int(digest[:16], 16)).shuffle(slots)
    arms, cells, args = {a["name"]: a for a in spec["arms"]}, {}, []
    for i, (arm, rep) in enumerate(slots, 1):
        cid = f"c{i:02d}"
        cell = run / "cells" / cid
        shutil.copytree(run / "fixture", cell)
        line = spec["task"].replace("{RUN}", cell.as_posix())
        task = (f"{texts[arm]}\n\n{line}" if arm in texts else line) + "\n"
        (cell / "TASK.md").write_bytes(task.encode("utf-8"))
        cells[cid] = {"arm": arm, "rep": rep, "task": task}
        args.append({"id": cid, "effort": arms[arm]["effort"], "model": arms[arm]["model"]})
    state = {"spec_file": Path(spec_path).resolve().as_posix(), "spec_hash": digest,
             "fixture_hash": tree_hash(run / "fixture"), "spec": spec, "cells": cells}
    (run / "cells.json").write_text(json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    (run / "mark.py").write_bytes(MARK.encode("utf-8"))
    minutes = max(MINUTES[a["effort"]] for a in spec["arms"]) + (5 if spec["web"] else 0)
    return 0, {"ok": True, "args": {"run": run.as_posix(), "python": sys.executable, "web": spec["web"],
                                    "cells": args}, "cells": len(cells), "est_agents": len(cells),
               "est_minutes": minutes}

def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles default to a legacy code page
    parser = Parser(prog="vafer_eval.py", description="Run briefs of one stage side by side on a frozen fixture.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name, places in (("prep", ("spec", "run")),):
        p = sub.add_parser(name)
        for place in places:
            p.add_argument(place, type=Path)
    try:
        a = parser.parse_args(argv)
        code, out = {"prep": lambda: cmd_prep(a.spec, a.run)}[a.cmd]()
    except Refuse as exc:
        code, out = 2, {"ok": False, "error": str(exc), **({"errors": exc.errors} if exc.errors else {})}
    print(json.dumps(out, ensure_ascii=False))
    return code

if __name__ == "__main__":
    sys.exit(main())
