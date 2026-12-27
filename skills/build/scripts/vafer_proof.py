"""Show that a task's test notices its change: run it once more with the task's work files put back to HEAD.

When that run breaks before an assertion, as it does for a new module, a second one keeps the Python files and empties
the functions the task added or changed. check() returns the ledger's proof entry, proof_report() sums them up.
park() saves the edits of a task that failed twice as a patch and puts its files back to HEAD.
While files are swapped, <run>/removed.json names their stored versions; rerun() and park() put them back at the end and
restore() after a crash, all through put_back(). Only park() writes the index, and only the entries of its task.
"""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path, PurePosixPath
import ast
import os
import re
import stat
import time
import warnings

from vafer_delivery import (DIFF, MARKER, changed, git, git_run, listed, project_file, record, survey, tidy, unwanted,
                            write_whole)
from vafer_lock import await_index
from vafer_plan import exempt_reason, read_text
from vafer_verify import patient, read_record, remove_empty, run_cmd, test_result
from vafer_workspace import FIX, prepare_output

TEST_FOLDERS = {"test", "tests", "__tests__", "testdata"}
TEST_NAME = re.compile(r"test_.*\..*|.*_test\..*|.*\.test\..*|.*\.spec\..*|.*_spec\..*|conftest\.py|.*Tests?\.[^.]+")
ANSI = re.compile(r"\x1b\[[0-9;]*m")
# What test runners print for an assertion that failed; a source line in a traceback that only names the class is not one.
ASSERTION = re.compile(r"""^FAIL:\ .* | ^\s*---\ FAIL:\ .* | ^E\s+assert\b.*
    | ^.*(?<!except\ )\bAssertion(?:Failed)?Error(?=\s*(?:[:\[]|$|at\b)).* | ^.*\bERR_ASSERTION\b.*
    | ^.*\bpanicked\ at\b.* | ^.*expect\(received\).* | ^.*\bFailed\ asserting\b.*
    | ^.*\bAssert\.\w+\(\)\ Failure\b.*""", re.M | re.X)
MISSING = re.compile(r"^.*(?:No module named|cannot import name|Cannot find module|unresolved import).*$", re.M)
ERROR = re.compile(r"^[^\S\n]*(?:E\s+)?[\w.]*(?:Error|Exception|error(?:\[\w+\])?)(?::.*)?$", re.M)
UNLOADED = re.compile(r"^ImportError: Failed to import test module|\bERROR collecting\b|\berrors? during collection\b", re.M)
RAN = re.compile(r"^Ran [1-9]\d* tests? in\b|^(?:=+ )?(?:.*, )?[1-9]\d* failed\b.* in [\d.]+s", re.M)
NO_ASSERTION = "the test fails without the change, but on no assertion"
UNFINISHED = "emptied the test did not run to its end"
WEAK = re.compile(rf"{NO_ASSERTION}: (?P<line>.*?)(?P<end>; with (?:(?!; with ).)+ {UNFINISHED})?")
NAMED = re.compile(r"[\w.]*(?:Error|Exception|error)(?: ?\[\w+\])?(?=:|$)|exit -?\d+$")
VACUOUS = "the test passes without the change, so it proves nothing: assert the new behaviour"


def is_test(path) -> bool:
    *folders, name = path.split("/")
    return bool(TEST_FOLDERS.intersection(f.casefold() for f in folders) or TEST_NAME.fullmatch(name))


def contents(repo, wanted) -> list:
    """The bytes of each object, in order, from one git process."""
    if not wanted:
        return []
    out, data = [], git(repo, "cat-file", "--batch", raw=True, data="".join(x + "\n" for x in wanted).encode("utf-8"))
    for name in wanted:
        head, _, data = data.partition(b"\n")
        if not re.fullmatch(rb"[0-9a-f]+ blob \d+", head):
            raise ValueError(f"git has no stored version for {name}")
        size = int(head.split()[2])
        out.append(data[:size])
        data = data[size + 1:]
    return out


def digest(version):
    return version and sha256(version[0]).hexdigest()


def on_disk(path):
    """(bytes, permission bits), or None when there is no file."""
    try:
        return path.read_bytes(), stat.S_IMODE(path.stat().st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return None


def put(root, path, version, stay=()):
    """Give one file these bytes and permission bits, or remove it, with the folders that are empty then and not in stay.
    Its modification time is new on purpose."""
    if path.exists() and not os.access(path, os.W_OK):
        path.chmod(stat.S_IMODE(path.stat().st_mode) | stat.S_IWUSR)
    if version is None:
        path.unlink(missing_ok=True)
        remove_empty(path.parent, root, stay)
        return
    data, mode = version
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if stat.S_IMODE(path.stat().st_mode) != mode:
        path.chmod(mode)


def head_entries(repo, names) -> dict:
    """The (mode, object) that HEAD holds for each file; a file that HEAD lacks is missing."""
    found = {}
    for entry in filter(None, git(repo, "ls-tree", "-z", "HEAD", "--", *names, raw=True).split(b"\0")):
        meta, name = entry.split(b"\t", 1)
        kind, _, blob = meta.decode().split()
        found[name.decode("utf-8", "replace")] = kind, blob
    return found


def head_versions(repo, names):
    """Each file as a checkout of HEAD would write it, filters and line endings included; None when HEAD lacks it."""
    root, found = Path(repo).resolve(), dict.fromkeys(names)
    for name, (kind, _) in head_entries(repo, names).items():
        if kind not in ("100644", "100755"):
            raise LookupError(f"{name} is a link in HEAD, so its old version was not tried")
        now = on_disk(root / name)
        mode = now[1] if now else 0o644
        if os.name != "nt":
            mode = mode | 0o111 if kind == "100755" else mode & ~0o111
        found[name] = git(repo, "cat-file", "--filters", f"HEAD:{name}", raw=True), mode  # --batch reports unfiltered sizes
    return found


def exchange(repo, name, version, known, stay, kept) -> bool:
    """Give a declared file this version. When the content on disk is neither this nor known by its digest, somebody
    has just edited the file: git keeps it as a blob, and the list kept names both. Returns whether the file was written."""
    root = Path(repo).resolve()
    path = project_file(root, name)
    now = on_disk(path)
    if now == version:
        return False
    if now and digest(now) not in (digest(version), *known):
        blob = git(repo, "-c", "core.fsync=loose-object", "hash-object", "-w", "--no-filters", "--stdin", data=now[0])
        kept.append(f"{name} as git blob {blob}")
    patient(lambda: put(root, path, version, stay))
    return True


def note_kept(run, tid, found, kept):
    """Add replaced edits to the list kept, and name them in an event at once: the gate can still die."""
    kept += found
    state = read_record(run / "run.json")
    if found and {"repo", "base", "branch"} <= state.keys():
        record(run, state, "gate", "kept", tid, reason="replaced later edits, kept " + ", ".join(found))


def put_back(repo, run, marker, kept) -> list:
    """The one way back, for a normal end and for recovery. The marker goes only when every file is in place. Returns the
    files it wrote and adds the edits that it replaced to the list kept."""
    root, done, problems, found = Path(repo).resolve(), [], [], []
    stay = {root / name for name in marker.get("folders", [])}
    files = {name: entry["new"] for name, entry in marker["files"].items()}
    stored = iter(contents(repo, [new["blob"] for new in files.values() if new]))
    for name, new in files.items():
        version = new and (next(stored), new["mode"])
        try:
            if exchange(repo, name, version, (marker["files"][name]["old"],), stay, found):
                done.append(name)
        except (OSError, ValueError) as exc:
            problems.append(f"{name}: {exc}")
    note_kept(run, marker.get("task"), found, kept)
    if problems:
        raise ValueError(f"cannot put the task's files back, {run / MARKER} still names them: " + "; ".join(problems))
    patient((run / MARKER).unlink)
    return done


def stored(repo, now) -> dict:
    """Keep each file that is on disk as a git object, byte for byte. Returns its entry for the marker."""
    present = [name for name, version in now.items() if version]
    blobs = git(repo, "-c", "core.fsync=loose-object", "hash-object", "-w", "--no-filters", "--stdin-paths",
                data="".join(name + "\n" for name in present).encode("utf-8")).split()
    return {name: {"blob": blob, "mode": now[name][1], "sha256": digest(now[name])}
            for name, blob in zip(present, blobs, strict=True)}


def mark(repo, run, task, work, files, folders=()) -> dict:
    """Write down what put_back() has to do, before the first project file changes. It leaves these folders, even empty."""
    marker = {"task": task["id"], "branch": git(repo, "symbolic-ref", "--short", "HEAD"), "work": sorted(work), "files": files,
              "folders": sorted(folders)}
    write_whole(run / MARKER, marker)
    return marker


def rerun(repo, run, task, versions, log, limit, kept):
    """Run the task's command with these versions in place, then restore every declared file exactly. What somebody wrote
    into one of them meanwhile is added to the list kept."""
    root = Path(repo).resolve()
    prepare_output(run, tasks=[task])  # a run started by an older version does not ignore the new records yet
    now = {name: on_disk(project_file(root, name)) for name in dict.fromkeys(task["files"])}
    new = stored(repo, now)
    marker = mark(repo, run, task, versions, {
        name: {"new": new.get(name), "old": digest(versions.get(name, now[name]))} for name in now},
        {folder.as_posix() for name in now for folder in PurePosixPath(name).parents if (root / folder).is_dir()})
    try:
        for name, version in versions.items():
            patient(lambda: put(root, root / name, version))
        return run_cmd(task.get("lines") or task["run"], repo, log, limit)
    finally:
        put_back(repo, run, marker, kept)


def index_lines(entries, names, none) -> bytes:
    """Input for git update-index: these entries, and no entry for the other names."""
    lines = [f"0 {none}\t{name}\0" for name in names if name not in entries]
    return "".join(lines + [f"{kind} {blob}\t{name}\0" for name, (kind, blob) in entries.items()]).encode("utf-8")


def unstage(repo, names):
    """Give these files the index entries that HEAD has. The files on disk stay as they are."""
    await_index(repo)
    none = "0" * len(git(repo, "rev-parse", "HEAD"))
    git(repo, "update-index", "-z", "--index-info", data=index_lines(head_entries(repo, names), names, none))


def move_branch(repo, old, new, names):
    """Move the branch between two commits that differ in these files alone, and their index entries with it.
    The files on disk stay as they are."""
    git(repo, "update-ref", "-m", "vafer gate", "HEAD", new, old)
    unstage(repo, names)


def save_patch(repo, run, patch, now, new, head, none):
    """Write the difference between HEAD and these files as a patch. The project's index is not used."""
    index = run / "parked.index"
    leftovers = index, run / "parked.index.lock"

    def runs(name):  # Windows has no such bit, so there the file keeps what HEAD says
        return head.get(name, ("", ""))[0] == "100755" if os.name == "nt" else now[name][1] & stat.S_IXUSR
    entries = {name: ("100755" if runs(name) else "100644", entry["blob"]) for name, entry in new.items()}
    try:
        for path in leftovers:
            path.unlink(missing_ok=True)
        git(repo, "read-tree", "HEAD", index=index)
        git(repo, "update-index", "-z", "--index-info", index=index, data=index_lines(entries, now, none))
        diff = git(repo, *DIFF, "--no-textconv", "--no-renames", "--cached", "--binary", "HEAD", index=index, raw=True)
    finally:
        for path in leftovers:
            path.unlink(missing_ok=True)
    if not diff:
        return
    # git converts line endings when it writes a text file; these settings keep the ones in the patch
    converts = git_run(repo, "config", "--type=bool", "core.autocrlf").stdout.strip() == b"true"
    how = f"git -c core.{'autocrlf=input' if converts else 'eol=lf'} apply {patch.relative_to(Path(repo).resolve()).as_posix()}"
    patch.parent.mkdir(parents=True, exist_ok=True)
    with patch.open("wb") as fh:
        fh.write(f"Unfinished edits, restored from the project folder by: {how}\n".encode("utf-8") + diff)
        fh.flush()
        os.fsync(fh.fileno())


def park(repo, run, task, kept=None) -> str:
    """Save a task's unfinished edits as logs/<id>-parked.patch, then put its files and their index entries back to HEAD.
    An edit that is made meanwhile is added to the list kept. Returns the path of the patch, or "" when there was nothing to save. The patch is complete before a file changes,
    and the marker lets restore() finish an interrupted move."""
    patch, dirty = run / "logs" / f"{task['id']}-parked.patch", set(changed(repo))
    if work := [name for name in dict.fromkeys(task["files"]) if name in dirty]:
        root = Path(repo).resolve()
        now = {name: on_disk(project_file(root, name)) for name in work}
        head, old, none = head_entries(repo, work), head_versions(repo, work), "0" * len(git(repo, "rev-parse", "HEAD"))
        prepare_output(run, tasks=[task])
        save_patch(repo, run, patch, now, stored(repo, now), head, none)
        back = {name: version and {"blob": git(repo, "-c", "core.fsync=loose-object", "hash-object", "-w", "--no-filters", "--stdin",
                                               data=version[0]), "mode": version[1], "sha256": digest(version)}
                for name, version in old.items()}
        unstage(repo, work)
        put_back(repo, run, mark(repo, run, task, work, {
            name: {"new": back[name], "old": digest(now[name])} for name in work}), [] if kept is None else kept)
    return str(patch) if patch.is_file() else ""


def restore(repo, run) -> list:
    """Finish what a killed rerun left behind. Returns the files it wrote, none when there was nothing to do."""
    path = run / MARKER
    if not path.exists():
        return []
    marker = read_record(path)
    files = marker.get("files")
    if not (isinstance(files, dict) and files and isinstance(marker.get("branch"), str) and isinstance(marker.get("folders", []), list)
            and all(isinstance(e, dict) and "old" in e and (e.get("new") is None or isinstance(e["new"], dict)
                    and re.fullmatch("[0-9a-f]{40,64}", str(e["new"].get("blob")))
                    and type(e["new"].get("mode")) is int) for e in files.values())):
        raise ValueError(f"{path} is damaged: put the task's files back by hand, then delete it")
    here = git_run(repo, "symbolic-ref", "--short", "-q", "HEAD").stdout.decode("utf-8").strip()
    if here != marker["branch"]:
        raise ValueError(f"{path} names files to put back on {marker['branch']}; switch back to it first")
    kept = []
    done = put_back(repo, run, marker, kept)
    state = read_record(run / "run.json")
    if {"repo", "base", "branch"} <= state.keys():
        record(run, state, "restore", "ready", marker.get("task"),
               reason="put back after an interrupted gate: " + (", ".join(done) or "nothing left to do")
                      + ("; replaced later edits, kept " + ", ".join(kept) if kept else ""))
    return done


def one_line(text):
    text = " ".join(re.sub(r"^\s*E\s+", "", text).split())
    return text if len(text) <= 200 else text[:199] + "…"


def verdict(log, code, seconds) -> dict:
    """Read the run without the change: only a failed assertion proves that the test looks at the new behaviour."""
    say = lambda result, reason: {"result": result, "reason": reason, "exit": code, "seconds": seconds}  # noqa: E731
    if code is None:
        return say("weak", f"the test did not finish within {seconds:g} seconds without the change")
    outcome = test_result(log, code)
    if outcome == "PASS":
        return say("vacuous", VACUOUS)
    if outcome == "INCOMPLETE":
        return say("weak", "no tests ran without the change")
    output = ANSI.sub("", read_text(log).replace("\r\n", "\n").partition("\n")[2])  # the first line is the command
    if found := ASSERTION.findall(output):  # unittest prints the test's name first, then what differed
        return say("proven", one_line(min(found, key=lambda line: line.startswith("FAIL: "))))
    errors = MISSING.findall(output) or ERROR.findall(output) or [x for x in output.splitlines() if x.strip()]
    return say("weak", f"{NO_ASSERTION}: " + (one_line(errors[-1]) if errors else f"exit {code}"))


def without_output(reason) -> list:
    """What a text for everybody shows in place of this reason, and of the line of test output in it: the name of the
    error. The rest of the line can hold a path, an address or a password. As [(text, replacement)], the longer first."""
    if not (found := WEAK.fullmatch(reason)):
        return []
    name = NAMED.match(found["line"])
    short = NO_ASSERTION + (f": {name[0]}" if name else "") + (found["end"] or "")
    return [(reason, short), *([(found["line"], name[0])] if name else [])]


def functions(node, prefix=""):
    """(qualified name, node) of every function and method. What is inside a function belongs to it."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield prefix + child.name, child
        elif isinstance(child, (ast.stmt, ast.excepthandler, ast.match_case)):
            yield from functions(child, f"{prefix}{child.name}." if isinstance(child, ast.ClassDef) else prefix)


def does_nothing(statement):
    value = getattr(statement, "value", None)
    return (isinstance(statement, ast.Pass) or isinstance(statement, ast.Expr) and isinstance(value, ast.Constant)
            or isinstance(statement, ast.Return) and (value is None or isinstance(value, ast.Constant) and value.value is None))


def empty_functions(old, new):
    """The new source with each added or changed function returning None at once, and their names. None when none would
    change or the source cannot be read. A docstring stays; functions named test_* hold a test, not the work."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(new)
            try:
                before = {(name, ast.dump(node)) for name, node in functions(ast.parse(old or b""))}
            except (SyntaxError, ValueError):
                before = set()
        names = []
        for name, node in functions(tree):
            if (node.name.startswith("test_") or all(map(does_nothing, node.body)) or (name, ast.dump(node)) in before):
                continue
            node.body = node.body[:ast.get_docstring(node) is not None] + [ast.Return(ast.Constant(None))]
            names.append(name)
        return (ast.unparse(tree).encode("utf-8"), list(dict.fromkeys(names))) if names else None
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def started_by(run, name):
    """The Run line starts this file itself, so the file may be the test."""
    words = re.split(r"[\s\"'=:;&|]+", run.replace("\\", "/"))
    module = re.escape(name.removesuffix(".py").replace("/", "."))
    return (name in {word.removeprefix("./") for word in words}
            or re.search(rf"\s-m\s+(?:(?:unittest|pytest)\s+)?(?:-\S+\s+)*{module}(?![\w.])", run) is not None)


def emptied_versions(repo, run_line, work):
    """What the emptied run puts in place, and the names of the emptied functions."""
    root, versions, names = Path(repo).resolve(), {}, []
    now = {name: on_disk(project_file(root, name)) for name in work
           if name.endswith(".py") and not started_by(run_line, name)}
    try:
        old = head_versions(repo, [name for name in now if now[name]]) if any(now.values()) else {}
    except LookupError:
        return {}, []
    for name, before in old.items():
        if found := empty_functions(before and before[0], now[name][0]):
            versions[name] = found[0], now[name][1]
            names += found[1]
    return versions, names


def emptied_verdict(weak, names, log, code, seconds) -> dict:
    """Read the run with the functions emptied. An error counts too, provided that the test ran."""
    who = ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")
    say = lambda result, reason: {"result": result, "reason": reason, "exit": code, "seconds": seconds}  # noqa: E731
    outcome = "TIMEOUT" if code is None else test_result(log, code)
    if outcome == "PASS":
        return say("vacuous", f"the test passes with {who} emptied, so it proves nothing: assert what they return or change")
    if outcome == "FAIL":
        command, _, output = ANSI.sub("", read_text(log).replace("\r\n", "\n")).partition("\n")
        ran = RAN.search(output)
        # an assertion can also fail while the module loads: then unittest reports no test, or a load failure
        loaded = re.search(r"^FAIL: ", output, re.M) or not UNLOADED.search(output) and (ran or "unittest" not in command)
        if loaded and (found := ASSERTION.findall(output) or ran and (ERROR.findall(output) or ["an error"])):
            return say("proven", one_line(f"with {who} emptied: " + one_line(min(found, key=lambda x: x.startswith("FAIL: ")))))
    return {**weak, "reason": f"{weak['reason']}; with {who} {UNFINISHED}"}


def check(repo, run, task, seconds, timeout, trace=None) -> dict:
    """The proof entry for a task whose test just passed in the given number of seconds. A correction can bring its
    own, for example when a recorded failure of the suite already is the run without the change.
    trace takes, in its lists left and kept, the files that its runs leave behind and the edits that they replace."""
    trace = trace or {"left": [], "kept": []}
    log, second = (run / "logs" / f"{task['id']}-{kind}.log" for kind in ("removed", "emptied"))
    for path in (log, second):  # an earlier attempt's log says nothing about this one
        path.unlink(missing_ok=True)
    if known := task.get("known"):
        return known
    if reason := exempt_reason(task.get("proof")):
        return {"result": "exempt", "reason": reason}
    dirty = set(changed(repo))
    work = [name for name in dict.fromkeys(task["files"]) if name in dirty and not is_test(name)]
    if not work:
        return {"result": "exempt", "reason": "only tests changed"}

    def attempt(versions, path, how):
        seen = survey(repo)
        code, spent = rerun(repo, run, task, versions, path, min(timeout, max(60, 3 * seconds + 30)), trace["kept"])
        ignoring = tidy(repo, run, task["id"], seen, trace["left"], task["files"])
        if stray := set(changed(repo)) - set(task["files"]):
            raise ValueError(f"the test changed files outside its task when it ran {how}: " + listed(unwanted(stray, ignoring)))
        return path, code, spent
    try:
        versions = head_versions(repo, work)
    except LookupError as exc:
        found = {"result": "weak", "reason": exc.args[0], "exit": None, "seconds": 0}
        log.write_text(f"Not run without the change: {exc.args[0]}\n", encoding="utf-8")  # the reviewer reads this log
    else:
        found = verdict(*attempt(versions, log, "without the change"))
    if found["result"] == "weak":
        versions, names = emptied_versions(repo, task["run"], work)
        if versions:
            found = emptied_verdict(found, names, *attempt(versions, second, "with its functions emptied"))
    return found


def proof_report(state, history, review) -> dict:
    """The tasks in history per proof result, with the reasons. history holds the ledger entries of the finished tasks
    and of a committed correction, review a review of the current commit or {}. An exemption the reviewer rejects counts as weak."""
    report = {"proven": [], "weak": {}, "exempt": {}, "unrecorded": []}
    judged = review.get("proof") if isinstance(review.get("proof"), dict) else {}
    for tid in (tid for tid in (*(task["id"] for task in state["tasks"]), FIX) if history.get(tid)):
        proof = history[tid][-1].get("proof")
        result, reason = (proof.get("result"), str(proof.get("reason", ""))) if isinstance(proof, dict) else (None, "")
        item = judged.get(tid)
        if result == "exempt" and isinstance(item, dict) and item.get("met") is False:
            result, reason = "weak", f"the reviewer rejects the exemption: {reason}"
        if result == "proven":
            report["proven"].append(tid)
        elif result in ("weak", "exempt"):
            report[result][tid] = reason
        else:  # an entry from 0.9
            report["unrecorded"].append(tid)
    return report
