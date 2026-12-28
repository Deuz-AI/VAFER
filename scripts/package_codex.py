"""Build the portable Codex router from tracked source files. Never update in place."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
INDEX = "checksums.json"
ROUTER_UI = """interface:
  display_name: "VAFER · İş Akışı Seç"
  short_description: "Hedefine uygun VAFER becerisini seç ve uygula"
  default_prompt: "$vafer İsteğime uygun VAFER becerisini seç ve kullan."
"""


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT).decode("utf-8").rstrip("\n")


def version(root):
    manifests = root / ".claude-plugin"
    release = json.loads((manifests / "plugin.json").read_text("utf-8"))["version"]
    market = json.loads((manifests / "marketplace.json").read_text("utf-8"))
    readme = (root / "README.md").read_text("utf-8")
    if (not re.fullmatch(r"\d+\.\d+\.\d+", release)
            or [p["version"] for p in market["plugins"] if p["name"] == "vafer"] != [release]
            or f"**VAFER {release}**" not in readme or f"<sub>vafer {release} ·" not in readme):
        raise ValueError("plugin, catalog and README must agree on the release")
    return release


def adapter(name, text):
    text = text.replace(f"\nname: {name}\n", f"\nname: vafer:{name}\n", 1)
    text = text.replace("../../../", "../.source/").replace("From the VAFER root", "From the target project")
    text = re.sub(r"python (skills/[\w/.-]+\.py)\b", r'python "<VAFER>/\1"', text)
    note = ("Resolve `<VAFER>` to the folder containing "
            "[the bundled README](../.source/README.md). Resolve VAFER scripts there. "
            "Use the active project for tests, inputs and outputs.")
    return re.sub(r"^# .+$", lambda m: m[0] + "\n\n" + note, text, count=1, flags=re.M)


def router(release, commit):
    body = (ROOT / "AGENTS.md").read_text("utf-8")
    body = body.replace(".agents/skills/<name>/SKILL.md", "<name>/SKILL.md")
    body = body.replace("](skills/", "](.source/skills/")  # the pages it links, as adapter does for the entry points
    body = re.sub(r"\| vafer:([\w-]+) \|", r"| [$vafer:\1](\1/SKILL.md) |", body)
    return f"""---
name: vafer
description: Use when the user asks for VAFER (VAFER'i kullan, vaferi kullan, use VAFER). Choose a skill from the current goal.
metadata:
  version: "{release}"
  source: "https://github.com/Deuz-AI/VAFER/tree/{commit}"
---

{body}"""


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)


def digests(dest):
    files = {}
    for path in sorted(dest.rglob("*")):
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            raise ValueError(f"unexpected redirected file in package: {path}")
        if path.is_file() and path != dest / INDEX and "__pycache__" not in path.parts:
            files[path.relative_to(dest).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return files


def verify(dest):
    dest = dest.resolve()
    info = json.loads((dest / INDEX).read_text("utf-8"))
    if info["files"] != digests(dest):
        raise ValueError("package files differ from the checksum inventory")
    release = version(dest / ".source")
    main = (dest / "SKILL.md").read_text("utf-8")
    if (release != info["version"] or f'  version: "{release}"' not in main
            or f'/tree/{info["commit"]}"' not in main):
        raise ValueError("router version or commit differs from package")
    names = {p.parent.name for p in (dest / ".source/skills").glob("*/SKILL.md")}
    if not names or names != set(re.findall(r"\]\(([\w-]+)/SKILL\.md\)", main)):
        raise ValueError("router and source skills differ")
    for name in sorted(names | {""}):
        entry = dest / name
        text = (entry / "SKILL.md").read_text("utf-8")
        expected = "vafer:" + name if name else "vafer"
        if f"\nname: {expected}\n" not in text or not (entry / "agents/openai.yaml").is_file():
            raise ValueError(f"invalid entry point: {expected}")
        for link in re.findall(r"\]\(([^)#]+)", text):
            if "://" not in link:
                target = (entry / link).resolve()
                if not target.is_relative_to(dest) or not target.is_file():
                    raise ValueError(f"broken package link in {expected}: {link}")
    return info


def build(dest, tag=None):
    release, head = version(ROOT), git("rev-parse", "HEAD")
    if tag:
        if (tag != f"v{release}" or git("rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}") != head
                or git("status", "--porcelain", "--untracked-files=no")):
            raise ValueError("release packaging requires a clean checkout at its version tag")
    dest.mkdir(parents=True, exist_ok=False)
    tracked = git("ls-files", "-z", "--", "skills", ".agents/skills", ".claude-plugin",
                  "AGENTS.md", "README.md", "CHANGELOG.md", "LICENSE").strip("\0").split("\0")
    for relative in tracked:
        path = ROOT / relative
        # Normalize text so a Windows checkout and a Unix checkout ship identical bytes.
        text = path.read_text("utf-8")
        if relative.startswith(".agents/skills/"):
            output = dest / Path(relative).relative_to(".agents/skills")
            if output.name == "SKILL.md":
                text = adapter(output.parent.name, text)
        else:
            output = dest / ".source" / relative
        write(output, text)
    write(dest / "SKILL.md", router(release, head))
    write(dest / "agents/openai.yaml", ROUTER_UI)
    info = dict(version=release, commit=head, files=digests(dest))
    write(dest / INDEX, json.dumps(info, indent=2) + "\n")
    return verify(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new directory, or existing package with --verify")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--tag", help="require matching release tag at HEAD")
    mode.add_argument("--verify", action="store_true", help="check existing package without writing")
    args = parser.parse_args()
    try:
        result = verify(args.destination) if args.verify else build(args.destination, args.tag)
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print(f"VAFER {result['version']} ({result['commit']}) · {len(result['files'])} files verified")
