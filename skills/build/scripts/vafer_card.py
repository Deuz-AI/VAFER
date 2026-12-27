"""card.md: what a Build run proved for each requirement, and what is still open. It also reads as a pull request text."""
from __future__ import annotations

import re

from vafer_workspace import FIX

HEAD = "| Requirement | Task | Without the change | Commit | Review |\n|---|---|---|---|---|"
MARKUP = r"[\\`|*]|(?<![^\W_])_|_(?![^\W_])|<(?=[A-Za-z/!?])"  # what Markdown or HTML would act on
CODE = r"(?<!`)`[^`]+`(?!`)"
RANK = {"high": 0, "medium": 1, "low": 2}


def plain(value) -> str:
    """Any text on one line, safe in a table cell. Inline code stays code unless a pipe or backslash is in it."""
    def escape(found):
        text = found[0]
        return text if len(text) > 1 and not set("|\\").intersection(text) else re.sub(MARKUP, r"\\\g<0>", text)
    return re.sub(f"{CODE}|{MARKUP}", escape, "" if value is None else " ".join(str(value).split()))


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
    review = review if report["review"] == "current" else {}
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
