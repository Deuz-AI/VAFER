"""Plan grammar, dependency checks and scheduling for VAFER Build."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

MAX_TASKS, WIDTH = 12, 6
EFFORTS = ("low", "medium", "high")
TASK_HEAD = re.compile(r"^##\s+(T\d+)\s*:\s*(.*?)\s*$")
HEAD_FIELD = re.compile(r"^\s*\**(Goal|Suite|Spec)\**\s*:\**\s*(.*?)\s*$", re.I)
TASK_FIELD = re.compile(r"^\s*(?:[-*]\s+)?\**(Files|Needs|Consumes|Produces|Covers|Run|Proof|Effort|Risk|Do)\**\s*:\**\s*(.*?)\s*$", re.I)
CRITERION = re.compile(r"^\s*(?:[-*+]\s+|#{1,6}\s+|\d+\.\s+)?(?:\[[ xX]\]\s+)?[*`]*(AC\d+)\b[*`]*\s*[:.\-–—]?[*`]*\s*(.*)$", re.I)
PLACEHOLDER = re.compile(r"\b(?:TBD|TODO)\b|(?i:as appropriate)")
BAD_PATH = re.compile(r"^(?:[A-Za-z]:|[/\\~])|[*?\[]|/$")
EXEMPT = re.compile(r"exempt\s*:\s*(.*\w.*)", re.I)
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")

def read_text(path) -> str:
    return Path(path).read_bytes().decode("utf-8-sig", errors="replace")

def items(value: str, sep=r"[,;]") -> list:
    out = [x.strip().strip("`").strip() for x in re.split(sep, value or "")]
    return [x for x in out if x and x.lower() not in ("none", "-", "n/a")]

def norm_path(path: str) -> str:
    return re.sub(r"(^|/)(?:\./)+", r"\1", re.sub("/+", "/", path.replace("\\", "/")))

def exempt_reason(value) -> str:
    """The reason in a Proof line, or "" when the line is absent or says anything else."""
    found = EXEMPT.fullmatch((value or "").strip().strip("`").strip())
    return found[1].strip() if found else ""

def signatures(value: str) -> list:
    """Commas in arguments, generics and quoted defaults belong to the signature."""
    ends, quote, escape = [], "", False
    pairs = {"(": ")", "[": "]", "{": "}", "<": ">"}
    parts, start = [], 0
    for i, ch in enumerate(value):
        if quote:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == quote:
                quote = ""
        elif ch in "'\"`":
            quote = ch
        elif ch in pairs:
            ends.append(pairs[ch])
        elif ends and ch == ends[-1] and not (ch == ">" and value[i-1] in "-="):
            ends.pop()
        elif not ends and ch in ",;":
            parts.append(value[start:i])
            start = i + 1
    parts.append(value[start:])
    return items("\n".join(parts), r"\n")

def criterion_lines(spec_text):
    """(id, text) of every acceptance criterion, in order. What stands in a code fence is an example."""
    fence = None
    for line in spec_text.splitlines():
        fm = FENCE.match(line)
        if fm and not fence:
            fence = fm[1]
        elif fence:
            if fm and fm[1][0] == fence[0] and len(fm[1]) >= len(fence) and not fm[2].strip():
                fence = None
        elif m := CRITERION.match(line):
            yield m[1].upper(), m[2].strip()

def acceptance_ids(spec_text, flag):
    ids = []
    for key, text in criterion_lines(spec_text):
        if key in ids:
            flag("duplicate-criterion", None, f"{key} appears twice in the spec")
        elif not text:
            flag("empty-criterion", None, f"{key} needs an observable outcome")
        else:
            ids.append(key)
    return ids

def criterion_texts(spec_text) -> dict:
    return dict(criterion_lines(spec_text))

def parse(text: str):
    """Header fields before the first task, then '## T<n>: <title>' blocks. Do runs to the end of its block."""
    head, raw, cur, fence = {}, [], None, None
    for line in text.splitlines():
        fm, fenced = FENCE.match(line), fence  # inside a ``` or ~~~ fence every line is plain Do text
        if fm and (not fence or fm[1][0] == fence[0] and len(fm[1]) >= len(fence) and not fm[2].strip()):
            fence = None if fence else fm[1]
        if fenced:
            cur is not None and cur["do"] is not None and cur["do"].append(line)
        elif m := TASK_HEAD.match(line):
            cur = {"id": m[1], "title": m[2], "fields": {}, "do": None}
            raw.append(cur)
        elif line.startswith("## "):
            cur = None
        elif cur is None:
            if not raw and (h := HEAD_FIELD.match(line)):
                head.setdefault(h[1].capitalize(), h[2].strip("`"))
        elif cur["do"] is not None:
            cur["do"].append(line)
        elif f := TASK_FIELD.match(line):
            key = f[1].capitalize()
            if key == "Do":
                cur["do"] = [f[2]]
            else:
                cur["fields"].setdefault(key, f[2])
    tasks = []
    for r in raw:
        f = r["fields"]
        tasks.append({"id": r["id"], "title": r["title"], "files": [norm_path(p) for p in items(f.get("Files"))],
                      "needs": items(f.get("Needs"), r"[,;\s]+"), "consumes": signatures(f.get("Consumes", "")),
                      "covers": [x.upper() for x in items(f.get("Covers"), r"[,;\s]+")],
                      "produces": signatures(f.get("Produces", "")), "run": (f.get("Run") or "").strip().strip("`").strip(),
                      "proof": f.get("Proof"), "risk": (f.get("Risk") or "normal").strip().lower(),
                      "effort": (f.get("Effort") or "medium").strip().lower(),
                      "do": "\n".join(r["do"] or []).strip()})
    return head, tasks, ([cur and cur["id"]] if fence else [])  # the task holding a fence that never closed

def make_waves(tasks, done=(), width=WIDTH) -> list:
    """Dependency layers in plan order, each split so a wave shares no file and holds at most width tasks."""
    layer = {}
    for t in tasks:
        if t["id"] not in done:
            layer[t["id"]] = 1 + max([layer[n] for n in t["needs"] if n in layer] or [-1])
    waves = []
    for level in sorted(set(layer.values())):
        buckets = []
        for t in tasks:
            if layer.get(t["id"]) != level or t["id"] in done:
                continue
            files = {p.casefold() for p in t["files"]}
            b = next((b for b in buckets if len(b[0]) < width and not b[1] & files), None)
            if b is None:
                buckets.append(b := ([], set()))
            b[0].append(t["id"])
            b[1].update(files)
        waves += [b[0] for b in buckets]
    return waves

def estimate(n_tasks: int, n_waves: int) -> dict:
    return {"est_agents": n_tasks + n_waves + (2 if n_tasks else 1), "est_minutes": 5 * n_waves + 5}

def lint_text(text: str, width: int = WIDTH, spec_text: str = "") -> dict:
    head, tasks, unclosed = parse(text)
    flags = []
    flag = lambda kind, task, detail: flags.append({"kind": kind, "task": task, "detail": detail})  # noqa: E731
    for key in ("Goal", "Suite"):
        if not head.get(key):
            flag("missing-header", None, f"no '{key}:' line before the first task")
    if not tasks:
        flag("no-tasks", None, "no '## T<n>: <title>' blocks")
    if len(tasks) > MAX_TASKS:
        flag("too-many-tasks", None, f"{len(tasks)} tasks; split the plan into runs of at most {MAX_TASKS}")
    for tid in unclosed:
        flag("open-fence", tid, "a ``` or ~~~ fence is never closed, so every later line, task headings too, is Do text")
    criteria = acceptance_ids(spec_text, flag)
    covered = set()
    index, ancestors = {}, {}
    for i, t in enumerate(tasks):
        tid = t["id"]
        for key in t["covers"]:
            if key not in criteria:
                flag("unknown-criterion", tid, f"{key} is not declared in the spec")
            covered.add(key)
        if tid in index:
            flag("duplicate-id", tid, f"{tid} is used twice")
        index.setdefault(tid, i)
        for key in ("files", "run", "do"):
            if not t[key]:
                flag("missing-field", tid, f"no {key.capitalize()}: line")
        anc = set()
        for n in t["needs"]:
            if n not in {x["id"] for x in tasks}:
                flag("unknown-need", tid, f"Needs {n}, which is not in the plan")
            elif index.get(n, i) >= i:
                flag("later-need", tid, f"Needs {n}, which is not an earlier task")
            else:
                anc |= {n} | ancestors.get(n, set())
        ancestors.setdefault(tid, anc)
        produced = {p for a in anc for p in tasks[index[a]]["produces"]}
        for c in t["consumes"]:
            if c not in produced:
                flag("unproduced", tid, f"Consumes {c}, which no task in its Needs chain Produces")
        if PLACEHOLDER.search(" ".join([t["title"], t["run"], t["do"], t["proof"] or "", *t["files"]])):
            flag("placeholder", tid, "TBD, TODO or 'as appropriate' left in the task")
        for p in t["files"]:
            if BAD_PATH.search(p) or ".." in p.split("/"):
                flag("bad-path", tid, f"{p}: use a file path relative to the repo, no wildcards")
        if t["risk"] not in ("normal", "high"):
            flag("bad-risk", tid, "Risk must be normal or high")
        if t["proof"] is not None and not exempt_reason(t["proof"]):
            flag("bad-proof", tid, "Proof takes 'exempt: <reason>'; leave the line out to have the test checked")
        if t["effort"] not in EFFORTS:
            flag("bad-effort", tid, f"Effort {t['effort']}; use low, medium or high")
    for key in criteria:
        if key not in covered:
            flag("uncovered", None, f"{key} has no covering task")
    waves = make_waves(tasks, width=width)
    costs = estimate(len(tasks), len(tasks))
    costs["est_agents"] += sum(t["risk"] == "high" for t in tasks)
    return {"ok": not flags, "goal": head.get("Goal", ""), "suite": head.get("Suite", ""), "spec": head.get("Spec", ""),
            "criteria": criteria, "tasks": tasks, "waves": waves, "flags": flags, **costs}

def fingerprint(text, spec_text):
    return hashlib.sha256(json.dumps([text, spec_text], ensure_ascii=False).encode("utf-8")).hexdigest()

def lint_file(plan: Path, width: int, repo: Path | None = None):
    text = read_text(plan)
    spec = parse(text)[0].get("Spec")
    spec_path, spec_text = None, ""
    if repo is None:
        repo = next((p for p in plan.resolve().parents if (p / ".git").exists()), Path.cwd())
    repo = repo.resolve()
    if spec:
        sibling = plan.resolve().parent / spec
        spec_path = (sibling if sibling.is_file() else repo / spec).resolve()
        if spec_path.is_file():
            spec_text = read_text(spec_path)
    result = lint_text(text, width, spec_text)
    for task in result["tasks"]:
        for name in task["files"]:
            path = repo / name
            if (not path.resolve().is_relative_to(repo) or path.is_dir()
                    or name.split("/")[0].casefold() in (".git", ".vafer")):
                result["flags"].append({"kind": "bad-path", "task": task["id"],
                                        "detail": f"{name}: expected a project file"})
                result["ok"] = False
    if spec_path:
        result["spec"] = str(spec_path)
        if not spec_path.is_file():
            result["flags"].insert(0, {"kind": "missing-spec", "task": None, "detail": f"spec not found: {spec_path}"})
            result["ok"] = False
    result["fingerprint"] = fingerprint(text, spec_text)
    return result
