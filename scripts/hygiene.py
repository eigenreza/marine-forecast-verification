"""Hygiene scan of every public file in the repository.

Checks:
- dash characters (U+2013, U+2014) in text;
- local paths, user folders, e-mail addresses (other than the noreply author
  address), access tokens and round-the-clock claims;
- timestamps in PNG and PDF metadata;
- a list of terms that must not appear, given as keyed hashes (HMAC-SHA256 of
  each lowercased word or phrase), so the list itself reveals nothing. The key
  comes from the SCAN_KEY environment variable; without it this part is skipped.

Usage: python scripts/hygiene.py  (exit code 1 on any finding)
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TERMS = ROOT / "scripts" / "hygiene_terms.json"
SKIP_DIRS = {"node_modules", "dist", "__pycache__", "mlruns"}
SKIP_TOP = {"data", "_admin"}  # top-level folders kept out of Git
KEEP_DATA = ("data/regions/",)  # committed data files that are scanned too
TEXT_SUFFIXES = {
    ".py",
    ".md",
    ".toml",
    ".yml",
    ".yaml",
    ".json",
    ".ts",
    ".tsx",
    ".css",
    ".html",
    ".txt",
    ".ps1",
    ".sh",
    ".tf",
    ".cfg",
    ".ini",
    ".geojson",
    ".svg",
    "",
}
NOREPLY = "58678494+eigenreza@users.noreply.github.com"
PATTERNS = {
    "dash character": re.compile("[" + chr(0x2013) + chr(0x2014) + "]"),
    "local path": re.compile(r"[A-Za-z]:\\Users\\|/Users/[A-Za-z]|/home/[a-z]", re.I),
    "e-mail address": re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),
    "token": re.compile(
        r"\b(gsk_[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9]{20,})"
    ),
    "round-the-clock claim": re.compile(r"\b24\s*/\s*7\b"),
}
# Technical uses that contain otherwise flagged words.
ALLOW = [
    re.compile(r"^\s*jobs:\s*$", re.M),  # workflow YAML key
    re.compile(r"application[/=][a-z0-9.+-]+"),  # media types and their parameters
    re.compile(r"application_stack"),  # Terraform azurerm block name
    re.compile(r"web application", re.I),
    re.compile(r"cursor\s*[:=]|\.cursor\b"),  # the CSS and DOM property
]


def git_files() -> list[Path] | None:
    """Exactly the files Git would publish (tracked, or new and not ignored)."""
    import subprocess

    try:
        r = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=ROOT,
            capture_output=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    names = [n for n in r.stdout.decode("utf-8").split("\0") if n]
    return sorted(ROOT / n for n in names if (ROOT / n).is_file())


def public_files() -> list[Path]:
    from_git = git_files()
    if from_git is not None:
        return from_git
    # Outside a Git checkout: walk the folder with the same exclusions as .gitignore.
    out = []
    for p in ROOT.rglob("*"):
        rel = p.relative_to(ROOT).as_posix()
        parts = set(p.relative_to(ROOT).parts[:-1])
        if not p.is_file():
            continue
        hidden = any(d.startswith(".") and d != ".github" for d in parts)
        top = p.relative_to(ROOT).parts[0]
        if (parts & SKIP_DIRS or hidden or top in SKIP_TOP) and not rel.startswith(KEEP_DATA):
            continue
        if p.suffix == ".tsbuildinfo":
            continue
        if p.name in (".env",) or p.suffix in (".env",):
            continue
        out.append(p)
    return sorted(out)


def keyed(term: str, key: bytes) -> str:
    return hmac.new(key, term.encode(), hashlib.sha256).hexdigest()


WORD = re.compile(r"[a-z0-9]+(?:[-'][a-z0-9]+)*")


def normalize(term: str) -> str:
    """A term or phrase as lowercase words joined by single spaces."""
    return " ".join(WORD.findall(term.lower()))


def ngrams(text: str, n_max: int = 5) -> set[str]:
    words = WORD.findall(text.lower())
    out = set(words)
    for n in range(2, n_max + 1):
        out |= {" ".join(words[i : i + n]) for i in range(len(words) - n + 1)}
    return out


def png_has_time(data: bytes) -> bool:
    return (
        b"tIME" in data[:4096] or re.search(rb"tEXt(Creation Time|date:)", data[:65536]) is not None
    )


def scan() -> list[str]:
    key = os.environ.get("SCAN_KEY", "").encode()
    hashes = set(json.loads(TERMS.read_text())["hashes"]) if key and TERMS.exists() else set()
    findings = []
    for p in public_files():
        rel = p.relative_to(ROOT).as_posix()
        if rel == "scripts/hygiene_terms.json":
            continue
        # The scanner's own allow-patterns name the technical uses they allow.
        term_scan = rel != "scripts/hygiene.py"
        raw = p.read_bytes()
        if p.suffix == ".png" and png_has_time(raw):
            findings.append(f"{rel}: timestamp in PNG metadata")
            continue
        if p.suffix == ".pdf" and (b"/CreationDate" in raw or b"/ModDate" in raw):
            findings.append(f"{rel}: timestamp in PDF metadata")
            continue
        if p.suffix not in TEXT_SUFFIXES:
            continue
        text = raw.decode("utf-8", errors="ignore")
        for name, pat in PATTERNS.items():
            for m in pat.finditer(text):
                if name == "e-mail address" and (
                    m.group(0) == NOREPLY or p.name.endswith("-lock.json")
                ):
                    continue  # the author address, and third-party text in generated lock files
                if name == "local path" and rel == "scripts/hygiene.py":
                    continue
                line = text.count("\n", 0, m.start()) + 1
                findings.append(f"{rel}:{line}: {name}")
        if hashes and term_scan:
            cleaned = text
            for a in ALLOW:
                cleaned = a.sub(" ", cleaned)
            for g in ngrams(cleaned):
                if keyed(g, key) in hashes:
                    shown = f": {g!r}" if os.environ.get("SCAN_SHOW") else ""
                    findings.append(f"{rel}: a listed term ({len(g.split())} word){shown}")
    return findings


def main() -> int:
    if not os.environ.get("SCAN_KEY"):
        print("SCAN_KEY not set: the term list is skipped, the other checks run")
    findings = scan()
    for f in findings:
        print(f)
    print(f"{len(findings)} findings in {len(public_files())} files")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
