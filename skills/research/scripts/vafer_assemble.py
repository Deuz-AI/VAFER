#!/usr/bin/env python
"""vafer_assemble: the mechanical steps of a research run, built on vafer_check.py beside it.

Usage:
  python vafer_assemble.py fetch <run> <url> [<url> ...] [--check <path to vafer_check.py>]
  python vafer_assemble.py lint <run> <id> [--check <path to vafer_check.py>]
  python vafer_assemble.py build <run> [--order s1,s2,...] [--sources Kaynaklar] [--complete]
  python vafer_assemble.py evidence <run> [--host "<host line>"]
  python vafer_assemble.py check <run> [--check <path to vafer_check.py>]

fetch  vafer_check's fetch with parallel downloads; reads PDFs through pypdf when pdftotext is missing.
lint   vafer_check's figure, quote and citation checks on one section draft, so the researcher who
       wrote it can fix it while the pages are still fresh.
build  joins <run>/front.md (optional), <run>/sections/<id>.md in order and <run>/back.md (optional)
       into <run>/report.md. Every part cites with its own local numbers [1], [2] and ends with its own
       "## Sources" list; build renumbers by first citation and writes one list. --complete leaves out
       drafts that do not start with "## " or have no Sources list with a URL (a run that was cut off).
evidence  writes <run>/evidence.md from the "Row:" and "Conflict:" lines of notes/*.md.
check  vafer_check's report check; answers the flags of claims already marked † and prints the rest,
       then the figures that the answer or a table before the first section states firmly and a section hedges.

Stdlib only; pypdf is used when present. Findings are printed, not enforced: every command exits 0
unless a file is missing (exit 2).
"""
from __future__ import annotations

import argparse, concurrent.futures, datetime as dt, io, re, shutil, sys, tempfile, time, urllib.parse
from pathlib import Path

from vafer_check import URL_RX as URL

TIMEOUT, DEADLINE = 20, 45  # seconds: per network operation, and for one whole download

CITE = re.compile(r"\[(\d+(?:\s*[-–—]\s*\d+)?(?:\s*[,;]\s*\d+(?:\s*[-–—]\s*\d+)?)*)\]")
HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$")
ENTRY = re.compile(r"^\s*(?:[-*]\s*)?\[(\d+)\]:?\s+(.*)$|^\s*(\d+)\.\s+(.*)$")
TITLES = ("sources", "references", "kaynaklar", "kaynakça")
SIBLING = Path(__file__).resolve().parent / "vafer_check.py"
NOTE_LINE = re.compile(r"^\s*(?:[-*]\s*)?(Row|Conflict):\s*(.+?)\s*$", re.M)
HOST = "Claude Code | WebSearch | shell+python+network | workflow agents | files"
HEDGE = re.compile(r"†|~|(?<!\w)(?:yaklaşık|dolay|civar|muhtemel|tahmin|kesin değil|about|around|approximately"
                   r"|roughly|circa|c\.|probably|possibly)", re.I)
MAX_DISPUTES = 8  # rows in back.md's dispute table; settled disputes belong in the ledger of evidence.md

def norm_url(url: str) -> str:
    """Same key as vafer_check: no scheme, www., fragment, trailing slash or utm_* params."""
    parts = urllib.parse.urlsplit(url.strip().rstrip(".,;:"))
    query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith("utm_")]
    host = parts.netloc.lower().removeprefix("www.")
    return host + parts.path.rstrip("/") + ("?" + urllib.parse.urlencode(query) if query else "")

def expand(inner: str) -> list:
    out = []
    for piece in re.split(r"[,;]", inner):
        bounds = [int(x) for x in re.split(r"[-–—]", piece) if x.strip()]
        out.extend(range(bounds[0], bounds[-1] + 1) if len(bounds) == 2 else bounds)
    return out

def split_part(text: str) -> tuple:
    """(body lines, {local number: (url, entry text)}) of one draft."""
    lines = text.lstrip("﻿").replace("\r\n", "\n").split("\n")
    heads = [i for i, line in enumerate(lines)
             if (h := HEADING.match(line)) and h.group(1).strip().rstrip(":").casefold() in TITLES]
    if not heads:
        return lines, {}
    sources = {}
    for line in lines[heads[-1] + 1:]:
        m = ENTRY.match(line)
        url = URL.search(line) if m else None
        if url:
            sources.setdefault(int(m.group(1) or m.group(3)),
                               (url.group(0).rstrip(".,;:"), (m.group(2) or m.group(4)).strip()))
    return lines[:heads[-1]], sources

def natural(path: Path) -> list:  # gap sections (g11) after the planned ones (s1), s2 before s10
    return [path.stem.startswith("g")] + [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", path.stem)]

def first_line(path: Path) -> str:
    return path.read_text(encoding="utf-8").lstrip("\ufeff").split("\n", 1)[0].strip() if path.is_file() else ""

def ignore_research_outputs(run):
    if run.parent.name != "research" or run.parent.parent.name != ".vafer":
        return
    ignore = run / ".gitignore"
    real = run.absolute().parents[2].resolve() / ".vafer" / "research" / run.name  # only the project root may be an alias
    if ignore.exists() or ".." in run.parts or run.resolve() != real:
        return
    names = [".gitignore", "plan.md", "front.md", "back.md", "report.md", "share.md", "evidence.md",
             "check.md", "conflicts.md", "pages/index.tsv", "before-edit/front.md"]
    for folder in ("sections", "notes", "before-edit", "pages"):
        for p in (run / folder).glob("*"):
            if re.fullmatch(r"[sg]\d+\.md" if folder != "pages" else r"[a-f0-9]{12}\.(txt|failed)", p.name):
                names.append(f"{folder}/{p.name}")
    with ignore.open("x", encoding="utf-8", newline="\n") as fh:
        fh.writelines(f"/{name}\n" for name in names)


def build(run: Path, order=None, title="Kaynaklar", complete=False, share=False) -> dict:
    """Write <run>/report.md; return counts and warnings."""
    drafts = {p.stem: p for p in sorted((run / "sections").glob("*.md"), key=natural)}
    ids = [i for i in order if i in drafts] if order else list(drafts)
    warnings = [f"--order names {i}, but sections/{i}.md does not exist" for i in order or [] if i not in drafts]
    warnings += [f"sections/{i}.md is not in --order and was left out" for i in drafts if i not in ids]
    unfinished = [i for i in ids if complete and not (first_line(drafts[i]).startswith("## ")
                                                      and split_part(drafts[i].read_text(encoding="utf-8"))[1])]
    ids = [i for i in ids if i not in unfinished]
    warnings += [f"sections/{i}.md is unfinished (no '## ' first line or no Sources list with a URL); left out as lost"
                 for i in unfinished]
    parts = [("front.md", run / "front.md")] + [(f"sections/{i}.md", drafts[i]) for i in ids] + [("back.md", run / "back.md")]
    loaded = [(name, *split_part(path.read_text(encoding="utf-8"))) for name, path in parts if path.is_file()]
    section_urls = {norm_url(url) for name, _, local in loaded if name.startswith("sections/")
                    for url, _ in local.values()}
    registry, bodies, words = {}, [], 0

    def number(name, n, local):
        if n not in local:
            warnings.append(f"{name}: [{n}] has no line under its Sources heading; the marker was dropped")
            return None
        url, entry = local[n]
        return registry.setdefault(norm_url(url), (len(registry) + 1, entry))[0]

    for name, lines, local in loaded:
        cited = set()

        def swap(m):
            cited.update(expand(m.group(1)))
            nums = sorted({g for n in expand(m.group(1)) if (g := number(name, n, local))})
            return "[" + ", ".join(map(str, nums)) + "]" if nums else ""

        body = "\n".join(CITE.sub(swap, line) for line in lines).strip()
        if not name.startswith("sections/"):
            warnings += [f"{name}: [{n}] {local[n][0]} is cited by no section" for n in sorted(cited & set(local))
                         if norm_url(local[n][0]) not in section_urls]
        warnings += [f"{name}: source [{n}] is listed but never cited" for n in sorted(set(local) - cited)]
        words += len(body.split())
        bodies.append(body)
        table = [line for line in body.split("\n") if line.startswith("|")]  # a header and a rule per table
        if name == "back.md" and (n := len(table) - 2 * sum(bool(re.fullmatch(r"\|[\s:|-]+", t)) for t in table)) > MAX_DISPUTES:
            warnings.append(f"back.md: {n} table rows; keep at most {MAX_DISPUTES}: open disputes and those behind the answer")
    entries = [f"[{n}] {entry}" for n, entry in sorted(registry.values())]
    report = "\n\n".join(b for b in bodies if b) + f"\n\n## {title}\n\n" + "\n".join(entries) + "\n"
    if share:
        report = re.sub(r"(?im)^(\[\d+\]) .*file:///.*$", r"\1 Local reference withheld", report)
        report = re.sub(r"(?i)file:///[^\s<>()\]]+", "[local path]", report)
        report = re.sub(r"(?i)(?<!\w)(?:[a-z]:[/\\]|/(?:home|Users)/)[^\n\x60<>]*", "[local path]", report)
    (run / ("share.md" if share else "report.md")).write_text(report, encoding="utf-8", newline="")
    ignore_research_outputs(run)
    return {"sections": len(ids), "words": words, "sources": len(entries), "warnings": warnings}

def evidence(run: Path, host=HOST) -> dict:
    """Write <run>/evidence.md from the Row: and Conflict: lines of notes/*.md; return counts and warnings."""
    cover, ledger, warnings = [], [], []
    for path in sorted((run / "notes").glob("*.md"), key=natural):
        title = first_line(run / "sections" / path.name).lstrip("#").strip() or path.stem
        found = [(kind, [c.strip() for c in text.split("|")]) for kind, text in NOTE_LINE.findall(path.read_text(encoding="utf-8"))]
        cover += [[title] + cells for kind, cells in found if kind == "Row"]
        ledger += [cells for kind, cells in found if kind == "Conflict"]
        warnings += [] if any(kind == "Row" for kind, _ in found) else [f"notes/{path.name} has no Row: lines"]

    def table(head, rows):
        n = len(head)
        return ["| " + " | ".join(head) + " |", "|" + "---|" * n] + ["| " + " | ".join((r + [""] * n)[:n]) + " |" for r in rows]
    lines = ["# Evidence", "", host, "", "## Method", "",
             f"- Plan: {len({r[0] for r in cover})} sections and {len(cover)} rows; one researcher per section, all in parallel.",
             f"- Each researcher saved page snapshots ({len(list((run / 'pages').glob('*.txt')))} in pages/), copied exact spans "
             "into receipts (notes/) and wrote its section; an editor then rewrote it, guarded by vafer_check.py diff.",
             "- The drafts were merged, and every cited figure, date and quote checked against receipts and snapshots, by script.",
             "", "## Coverage", "", *table(["section", "row", "state", "note"], cover), "",
             "## Conflict ledger", "", *table(["claim", "A says", "B says", "verdict", "settled"], ledger), "",
             "Source check: pending", "Source mix: pending", ""]
    (run / "evidence.md").write_text("\n".join(lines), encoding="utf-8", newline="")
    return {"rows": len(cover), "settled": sum(r[2:3] in (["COVERED"], ["CONFLICT"]) for r in cover),
            "conflicts": len(ledger), "open": sum(c[4:5] != ["settled"] for c in ledger), "warnings": warnings}

def load_check(check_script: Path):
    sys.path.insert(0, str(check_script.resolve().parent))
    import vafer_check
    return vafer_check

def pypdf_text(raw: bytes):
    """PDF text through pypdf; None when pypdf is missing or cannot read the file."""
    try:
        import pypdf
        return "\n".join(page.extract_text() or "" for page in pypdf.PdfReader(io.BytesIO(raw)).pages)
    except Exception:  # not installed, encrypted or damaged: the caller reports pdf-no-text
        return None

class Bounded:
    """A response whose whole body must arrive within DEADLINE seconds."""
    def __init__(self, resp):
        self.resp, self.headers, self.end = resp, resp.headers, time.monotonic() + DEADLINE
    def __enter__(self):
        return self
    def __exit__(self, *exc):
        self.resp.close()
    def read(self) -> bytes:
        chunks = []
        while chunk := self.resp.read(65536):
            chunks.append(chunk)
            if time.monotonic() > self.end:
                raise TimeoutError("slow download")
        return b"".join(chunks)

def fetch(run: Path, urls, check_script: Path) -> int:
    """vafer_check's fetch, with bounded downloads in parallel so one slow host cannot hold up a batch."""
    vc = load_check(check_script)
    if not shutil.which("pdftotext"):
        vc.pdf_text = pypdf_text
    opener = vc.urlopen
    vc.urlopen = lambda req, timeout=TIMEOUT: Bounded(opener(req, timeout=min(timeout, TIMEOUT)))
    pages = run / "pages"
    pages.mkdir(parents=True, exist_ok=True)

    def one(url):  # each download writes into its own folder, so a failure never replaces or removes a good
        with tempfile.TemporaryDirectory(dir=pages, prefix=".fetch-") as tmp:  # <hash>.txt, even one saved meanwhile
            status, saved, chars = vc.fetch_one(url, Path(tmp))
            name = saved if status == "ok" or not saved else Path(saved).stem + ".failed"
            if saved:  # a good page becomes <hash>.txt, a failed one <hash>.failed; shutil.move, not os.replace:
                shutil.move(Path(tmp, saved), pages / name)  # on Windows it copies when a reader holds the target open
        good = pages / (vc.hashlib.sha1(url.encode("utf-8")).hexdigest()[:12] + ".txt")  # fetch_one's name
        return status, name, chars, status != "ok" and good.exists()  # looked at after this download ended

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(one, urls))
    finally:
        vc.urlopen = opener
    index = pages / "index.tsv"  # read after the downloads: other researchers update it too
    lines = vc.read_text(index).splitlines() if index.exists() else []
    rows = {parts[0]: parts for parts in (line.split("\t") for line in lines) if parts[0]}
    for url, (status, name, chars, kept) in zip(urls, results):
        rows[url] = rows[url] if kept and url in rows else [url, name, status, dt.date.today().isoformat()]
        saved = f" (saved {name}, {chars} chars)" if name else ""
        print(f"ok {name} {chars} {url}" if status == "ok" else f"failed {status}{saved} {url}")
    vc.write_text(index, "".join("\t".join(r) + "\n" for r in rows.values()))
    return 0

def flag_rows(vc, path: Path) -> list:
    """(line index, cells) of every flag row in check.md."""
    rows = []
    for i, line in enumerate(vc.read_text(path).splitlines()):
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
        if len(cells) >= 6 and re.fullmatch(r"F\d+", cells[0]):
            rows.append((i, cells))
    return rows

def check(run: Path, check_script: Path) -> tuple:
    """vafer_check's report check; flags on claims already marked † are answered, the open ones returned."""
    vc = load_check(check_script)
    result, path = vc.check(run), run / "check.md"
    body, _ = vc.parse_report(vc.read_text(run / "report.md"))
    marked = {vc.excerpt(s) for s in vc.sentences(body) if "†" in s}
    lines, answered = vc.read_text(path).splitlines(), 0
    for i, cells in flag_rows(vc, path):
        if cells[5] == "disposition:" and cells[2] in marked:
            lines[i] = lines[i][: lines[i].rindex("disposition:")] + "disposition: † (marked in the report) |"
            answered += 1
    if answered:
        vc.write_text(path, "\n".join(lines) + "\n")
        result = vc.check(run)  # run again so that the summary counts these flags as answered
    return result, [cells for _, cells in flag_rows(vc, path) if cells[5] == "disposition:"]

def hedges(run: Path, check_script: Path) -> list:
    """Figures firm in report.md before the first section that a section sentence hedges (†, about, yaklaşık) nearby."""
    vc = load_check(check_script)
    body, _ = vc.parse_report(vc.read_text(run / "report.md"))
    heads = {first_line(p) for p in (run / "sections").glob("*.md")}
    start = next((i for i, line in enumerate(body) if line.strip() in heads), len(body))
    back = first_line(run / "back.md") or None
    end = next((i for i, line in enumerate(body) if i > start and line.strip() == back), len(body))
    words = lambda s: set(re.findall(r"[^\W\d_]{4,}", vc.tr_fold(vc.mask(s))))

    def values(s, near=None):  # figures other than day-sized integers; with near, only those within 30 chars of a hedge
        return {v for n in vc.numbers(s) if not (n.cands and n.cands[0][1] == 0 and n.cands[0][0] <= 31) for v, _ in n.cands
                if near is None or "†" in s or any(min(abs(h - n.start), abs(h - n.end)) <= 30 for h in near)}
    hedged = [(values(s, [m.start() for m in HEDGE.finditer(vc.mask(s))]), words(s), s)
              for s in vc.sentences(body[start:end]) if HEDGE.search(vc.mask(s))]
    out = []
    for s in (s for s in vc.sentences(body[:start]) if not HEDGE.search(vc.mask(s))):
        hit = next((h for h in hedged if values(s) & h[0] and len(words(s) & h[1]) >= 2), None)
        if hit:
            nums = ", ".join(sorted(map(str, values(s) & hit[0])))
            out.append(f"hedge-mismatch: {nums} is hedged in the body ({vc.excerpt(hit[2], 100)}) but firm in: {vc.excerpt(s, 100)}")
    return out

def lint(run: Path, sid: str, check_script: Path) -> list:
    """Flags for one section draft, from vafer_check's own checks."""
    vc = load_check(check_script)
    body, sources = vc.parse_report(vc.read_text(run / "sections" / f"{sid}.md"))
    checker, seen = vc.Checker(run), {}
    for sentence in vc.sentences(body):
        cited = checker.check_sentence(sentence, sources)
        for n in cited:
            seen.setdefault(n, sentence)
        urls = [sources[n] for n in cited if n in sources]
        if urls and all(checker.is_lead(u) for u in urls):
            checker.flag("lead-only", sentence, urls, "every cited source is lead-class (wiki, forum, blog, aggregator)")
    for n, sentence in seen.items():
        if n not in sources:
            checker.flag("dangling", sentence, [], f"[{n}] has no line under ## Sources")
    for n, url in sorted(sources.items()):
        if n not in seen:
            checker.flag("unused", f"[{n}] {url}", [url], "listed under ## Sources but never cited")
        if not checker.has_evidence(url):
            checker.flag("unverifiable", f"[{n}] {url}", [url], "no page snapshot and no receipt for this URL")
    for line in body:
        for m in vc.LEAK.finditer(line):
            checker.flag("label-leak", line, [], f"method word `{m.group(0)}` in the section text")
    return checker.flags

def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="python vafer_assemble.py", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    build_p = sub.add_parser("build", help="merge front.md, sections and back.md into report.md")
    build_p.add_argument("run", type=Path)
    build_p.add_argument("--order", default="", help="comma-separated section ids")
    build_p.add_argument("--sources", default="Kaynaklar", help="heading of the merged sources list")
    build_p.add_argument("--share", action="store_true", help="write share.md with local sources withheld")
    build_p.add_argument("--complete", action="store_true", help="leave out drafts that were cut off")
    evidence_p = sub.add_parser("evidence", help="write evidence.md from the Row: and Conflict: lines of the notes")
    evidence_p.add_argument("run", type=Path)
    evidence_p.add_argument("--host", default=HOST, help="the host line of evidence.md")
    lint_p = sub.add_parser("lint", help="check one section draft against receipts and snapshots")
    lint_p.add_argument("run", type=Path)
    lint_p.add_argument("id")
    fetch_p = sub.add_parser("fetch", help="download pages into <run>/pages, PDFs included")
    fetch_p.add_argument("run", type=Path)
    fetch_p.add_argument("urls", nargs="+")
    check_p = sub.add_parser("check", help="check report.md and print the flags that still need an answer")
    check_p.add_argument("run", type=Path)
    for p in (lint_p, fetch_p, check_p):
        p.add_argument("--check", type=Path, default=SIBLING, help="path to vafer_check.py")
    args = parser.parse_args(argv)
    if args.cmd in ("fetch", "check") and not args.check.is_file():
        print(f"error: missing {args.check}", file=sys.stderr)
        return 2
    if args.cmd == "fetch":
        return fetch(args.run, args.urls, args.check)
    if args.cmd == "check":
        if not (args.run / "report.md").is_file():
            print(f"error: missing {args.run / 'report.md'}", file=sys.stderr)
            return 2
        result, still_open = check(args.run, args.check)
        print(f"{result['summary']}\nSource mix: {result['mix']}")
        for cells in still_open[:60]:
            print(f"{cells[0]} {cells[1]}: {cells[4]} | in: {cells[2]}")
        print(f"{len(still_open)} open: answer each in the disposition cell of check.md" if still_open else "no open flags")
        print("\n".join(hedges(args.run, args.check)) or "no hedge-mismatch")
        return 0
    if args.cmd == "evidence":
        if not list((args.run / "notes").glob("*.md")):
            print(f"error: no notes in {args.run / 'notes'}", file=sys.stderr)
            return 2
        result = evidence(args.run, args.host)
        print(f"wrote evidence.md: {result['settled']}/{result['rows']} rows settled, {result['conflicts']} conflicts, "
              f"{result['open']} open")
        print("\n".join(f"warning: {w}" for w in result["warnings"]) or "no warnings")
        return 0
    if args.cmd == "build":
        if not list((args.run / "sections").glob("*.md")):
            print(f"error: no section drafts in {args.run / 'sections'}", file=sys.stderr)
            return 2
        result = build(args.run, [i.strip() for i in args.order.split(",") if i.strip()], args.sources, args.complete, args.share)
        print(f"built {'share.md' if args.share else 'report.md'}: {result['sections']} sections, {result['words']} words, {result['sources']} sources")
        print("\n".join(f"warning: {w}" for w in result["warnings"]) or "no warnings")
        return 0
    if not (args.run / "sections" / f"{args.id}.md").is_file() or not args.check.is_file():
        print(f"error: missing sections/{args.id}.md or {args.check}", file=sys.stderr)
        return 2
    flags = lint(args.run, args.id, args.check)
    for f in flags[:60]:
        print(f"{f['kind']}: {f['detail']} | in: {f['excerpt']}")
    print(f"lint: {len(flags)} flag{'s' if len(flags) != 1 else ''}" if flags else "lint: clean")
    return 0

if __name__ == "__main__":
    sys.exit(main())
