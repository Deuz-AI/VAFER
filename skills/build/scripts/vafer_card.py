"""card.md: what a Build run proved for each requirement, and what is still open. It also reads as a pull request text.
Everybody may read it: paths of the project are relative, the home folder is ~, a weak proof shows no line of test output
and no @name is left that GitHub would notify."""
from __future__ import annotations

import os
import re

from vafer_proof import without_output
from vafer_workspace import FIX

HEAD = "| Requirement | Task | Without the change | Commit | Review |\n|---|---|---|---|---|"
MARKUP = r"[\\`|*]|(?<![^\W_])_|_(?![^\W_])|<(?=[A-Za-z/!?])"  # what Markdown or HTML would act on
CODE = r"(?<!`)`[^`]+`(?!`)"
MENTION = r"(?<![^\W_])(?<![^\W_]_)@\w[\w-]*(?:[./][\w-]+)*"  # an address such as a@b.example has a letter before it
RANK = {"high": 0, "medium": 1, "low": 2}


def plain(value) -> str:
    """Any text on one line, safe in a table cell. Inline code stays code unless a pipe or backslash is in it,
    and a word with a leading @ becomes code."""
    def escape(found):
        text = found[0]
        if text[0] == "@":
            return f"`{text}`"
        if len(text) == 1:
            return "\\" + text
        return re.sub(f"{MENTION}|{MARKUP}", escape, text) if set("|\\").intersection(text) else text
    return re.sub(f"{CODE}|{MENTION}|{MARKUP}", escape, "" if value is None else " ".join(str(value).split()))


def folder(path):
    """A pattern for this folder and what follows it, in every spelling: any slashes, also doubled, any case, and a drive
    as Git Bash or WSL writes it. None for the root of a drive, which says nothing."""
    first, *parts = re.split(r"[\\/]+", str(path).rstrip("\\/"))
    if not any(parts):
        return None
    start = rf"(?:{first}|(?<![\w.])(?:/mnt)?/{first[0]})" if re.fullmatch("[A-Za-z]:", first) else r"(?<![\w.])" + re.escape(first)
    return re.compile(start + "".join(r"[\\/]+" + re.escape(part) for part in parts) + r"(?![\w-]|\.\w)"
                      r"(?P<rest>(?:[\\/]+[^\s\\/\"'`|<>:*?,;)\]][^\s\\/\"'`|<>:*?,;]*)*)", re.I)


def public(repo, weak):
    """A function that makes a value fit for everybody, with all texts in it: paths of the project become relative, the home
    folder becomes ~, and the reasons in weak lose their line of test output."""
    places = [(pattern, short) for paths, short in ((repo, ""), (os.path.expanduser("~"), "~")) if paths
              for path in dict.fromkeys((str(paths), os.path.realpath(paths))) if (pattern := folder(path))]
    output = sorted((pair for reason in weak for pair in without_output(reason)), key=lambda pair: -len(pair[0]))

    def clean(value):
        if isinstance(value, dict):
            return {key: clean(item) for key, item in value.items()}
        if isinstance(value, list):
            return [clean(item) for item in value]
        if not isinstance(value, str):
            return value
        for text, short in output:
            value = value.replace(text, short)
        for pattern, short in places:
            value = pattern.sub(lambda found: (short + re.sub(r"[\\/]+", "/", found["rest"])).removeprefix("/")
                                or "the project folder", value)
        return value
    return clean


def joined(*parts, sep=" · "):
    return sep.join(part for part in parts if part)


def without_change(proof, tid):
    """What the task's test did without the task's change."""
    if tid in proof["proven"]:
        return "the test fails"
    for result, words in (("weak", "not proven"), ("exempt", "exempt")):
        if tid in proof[result]:
            return joined(words, plain(proof[result][tid]), sep=": ")
    return "not recorded" if tid in proof["unrecorded"] else "not built"


def said(review, field, key) -> str:
    """The reviewer's evidence for a criterion or a task's proof, or "" without a usable verdict."""
    entries = review.get(field)
    item = entries.get(key) if isinstance(entries, dict) else None
    evidence = plain(item["evidence"]) if isinstance(item, dict) and isinstance(item.get("evidence"), str) else ""
    if isinstance(item, dict) and item.get("met") is False:
        return joined("not met", evidence, sep=": ")
    return evidence if isinstance(item, dict) and item.get("met") is True else ""


def row(*cells):
    return "".join(f"| {cell} " if cell else "| " for cell in cells) + "|"


def render(state, report, texts, review, history, testable) -> str:
    """The whole card. state is run.json, report what status found, texts the criteria by id, review is review.json,
    history the ledger entries per task, testable the number of tasks whose test has to be proven."""
    clean = public(state.get("repo"), report["proof"]["weak"].values())
    state, report, texts, history = map(clean, (state, report, texts, history))
    review = clean(review) if report["review"] == "current" else {}
    tasks, proof, met = state["tasks"], report["proof"], report["criteria"]["met"]
    names = {t["id"]: joined(t["id"], plain(t["title"]), sep=" ") for t in tasks} | {FIX: f"{FIX} Fix review findings"}
    proven = sum(t["id"] in proof["proven"] for t in tasks)

    def line(requirement, ids, verdict):
        shown = {tid: "its review rejected the first version" if tid in report.get("rejected", {}) and tid not in report["done"]
                 else without_change(proof, tid) for tid in ids}
        same = len(set(shown.values())) == 1
        return row(requirement, ", ".join(names[tid] for tid in ids),
                   shown[ids[0]] if same else ", ".join(f"{tid}: {what}" for tid, what in shown.items()),
                   ", ".join(f"`{history[tid][-1]['commit'][:7]}`" for tid in ids if tid in report["done"]), verdict)

    rows, criteria = [], state.get("criteria", [])
    for ac in criteria:
        verdict = said(review, "criteria", ac)
        if ac not in met and not verdict.startswith("not met"):
            verdict = "not verified"
        rows.append(line(joined(f"**{ac}**", plain(texts.get(ac)), sep=" "),
                         [t["id"] for t in tasks if ac in t.get("covers", [])], verdict))
    rows += [line("none", [t["id"]], said(review, "proof", t["id"])) for t in tasks
             if not set(criteria).intersection(t.get("covers", []))]
    if fix := history.get(FIX, [{}])[-1]:
        count, made = len(fix.get("points", [])), fix["status"] == "pass"
        what = {"pass": without_change(proof, FIX), "rejected": "no change, every point was rejected",
                "fail": "the correction failed" if fix.get("final") else "the first attempt failed, a second one is open"}
        rows.append(row(f"{count} review point{'' if count == 1 else 's'}", names[FIX], what[fix["status"]],
                        f"`{fix['commit'][:7]}`" if made else "", said(review, "proof", FIX)))

    findings = sorted(report["findings"], key=lambda f: RANK.get(str(f.get("severity")), 3))
    points = [plain(reason) for reason in report["reasons"]]
    points += [joined(plain(f.get("severity")), f"{plain(f['file'])}:{f['line']}", plain(f.get("claim"))) for f in findings]
    points += [joined(names[tid], without_change(proof, tid), said(review, "proof", tid)) for tid in names
               if tid in proof["weak"] or tid in proof["exempt"] or tid in proof["unrecorded"]]
    points += [joined(names[tid], f"{'the correction' if tid == FIX else 'two attempts'} failed, the edits are in logs/{tid}-parked.patch")
               for tid in report.get("patches", {})]
    points += [joined(names.get(tid, tid), f"its {'test runs' if tid in names else 'run'} left files that no task declares, now in logs/{tid}-left: "
                      + ", ".join(map(plain, files))) for tid, files in report.get("left", {}).items()]
    points += [joined(names.get(tid, tid), "the gate put the tested version back over later edits, git show prints them: "
                      + ", ".join(map(plain, edits))) for tid, edits in report.get("kept", {}).items()]
    points += [joined("commit made outside the gate", plain(x)) for x in report.get("unrecorded", [])]
    points += [joined("not judged", plain(x)) for x in review.get("declined", [])]

    summary = joined(f"**{report['result']}**", f"{len(report['done'])}/{len(tasks)} tasks", f"suite {report['suite']}",
                     f"{len(met)}/{len(criteria)} criteria" if criteria else "",
                     f"{proven}/{testable} tests proven" if testable else "", f"`{report['head'][:7]}`")
    parts = [f"# {plain(state.get('goal')) or 'Build'}", summary, "\n".join([HEAD, *rows])]
    if points:
        parts += ["## Open points", "\n".join("- " + point for point in points)]
    return "\n\n".join(parts) + "\n"
