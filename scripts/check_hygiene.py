#!/usr/bin/env python3
"""Repository hygiene, terminology allow-list, path, and prose-overlap gate."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

TEXT_SUFFIXES = {".py", ".json", ".toml", ".md", ".yml", ".yaml", ".txt", ".cff"}
SKIP_DIRS = {".git", "__pycache__", ".venv", "dist", "build", ".pytest_cache"}

BANNED_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("product_dnd", re.compile(r"\b(?:Dungeons\s*&\s*Dragons|D&D|OD&D|AD&D)\b", re.IGNORECASE)),
    ("publisher_tsr_wotc", re.compile(r"\b(?:TSR|Tactical\s+Studies\s+Rules|Wizards\s+of\s+the\s+Coast|WotC)\b", re.IGNORECASE)),
    ("product_chainmail", re.compile(r"\bChainmail\b", re.IGNORECASE)),
    ("product_wightbox", re.compile(r"\bWight-?Box\b", re.IGNORECASE)),
    ("product_swords_wizardry", re.compile(r"\bSwords\s*&\s*Wizardry\b", re.IGNORECASE)),
    ("product_blackmoor_greyhawk", re.compile(r"\b(?:Blackmoor|Greyhawk|3LBBs?)\b", re.IGNORECASE)),
    ("author_names", re.compile(r"\b(?:Gygax|Arneson|TheBasicExpert|Matt\s+Finch)\b", re.IGNORECASE)),
    ("tolkien_terms", re.compile(r"\b(?:Hobbits?|Balrogs?|Ents?|Nazgul|Mithril)\b", re.IGNORECASE)),
    ("local_home_path", re.compile(r"(?:/home/[A-Za-z0-9_.-]+|/mnt/[a-z]/|C:\\\\Users\\\\)", re.IGNORECASE)),
]


def iter_repo_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        if path.resolve() == Path(__file__).resolve():
            continue
        files.append(path)
    return files


def check_banned_terms(root: Path) -> list[str]:
    errors: list[str] = []
    for path in iter_repo_files(root):
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8")
        for line_no, line in enumerate(text.splitlines(), start=1):
            for label, pattern in BANNED_PATTERNS:
                if pattern.search(line):
                    errors.append(f"{rel}:{line_no}: banned pattern [{label}] -> {line.strip()[:120]}")
    return errors


def _normalize_words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _extract_prose_strings(obj: object) -> list[str]:
    out: list[str] = []
    if isinstance(obj, str):
        if len(obj.split()) >= 8:
            out.append(obj)
    elif isinstance(obj, dict):
        for val in obj.values():
            out.extend(_extract_prose_strings(val))
    elif isinstance(obj, list):
        for item in obj:
            out.extend(_extract_prose_strings(item))
    return out


def check_ngram_overlap(root: Path, compare_dir: Path, n: int = 8) -> list[str]:
    """Verify no n-gram of length >= n in rules/ or protocol/ appears in reference corpus."""
    ref_ngrams: set[tuple[str, ...]] = set()
    ref_files: list[Path] = []
    for sub in ("data", "rules", "references"):
        sub_dir = compare_dir / sub
        if sub_dir.exists():
            for p in sub_dir.rglob("*"):
                if p.is_file() and p.suffix.lower() in {".md", ".json", ".jsonl", ".toml", ".txt"}:
                    ref_files.append(p)

    for path in ref_files:
        words = _normalize_words(path.read_text(encoding="utf-8", errors="ignore"))
        for i in range(max(0, len(words) - n + 1)):
            ref_ngrams.add(tuple(words[i : i + n]))

    if not ref_ngrams:
        return [f"No reference n-grams loaded from {compare_dir}"]

    errors: list[str] = []
    target_dirs = [root / "rules", root / "protocol", root / "README.md", root / "ATTRIBUTION.md"]
    for target in target_dirs:
        paths = [target] if target.is_file() else sorted(target.rglob("*")) if target.exists() else []
        for path in paths:
            if not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            if path.suffix.lower() == ".json":
                strings = _extract_prose_strings(json.loads(path.read_text(encoding="utf-8")))
            else:
                strings = path.read_text(encoding="utf-8").splitlines()
            for chunk in strings:
                words = _normalize_words(chunk)
                for i in range(max(0, len(words) - n + 1)):
                    gram = tuple(words[i : i + n])
                    if gram in ref_ngrams:
                        errors.append(f"{rel}: {n}-gram overlap: {' '.join(gram)}")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check repo hygiene and prose originality.")
    parser.add_argument("--compare-dir", type=Path, default=None, help="Optional reference corpus directory for 8-gram overlap checking.")
    parser.add_argument("--ngram", type=int, default=8, help="Word n-gram window size (default: 8).")
    args = parser.parse_args(argv)

    errors = check_banned_terms(ROOT)
    if args.compare_dir is not None:
        errors.extend(check_ngram_overlap(ROOT, args.compare_dir.resolve(), n=args.ngram))

    if errors:
        for err in errors:
            print(f"HYGIENE FAIL: {err}", file=sys.stderr)
        return 1

    checked = len(iter_repo_files(ROOT))
    msg = f"HYGIENE PASS: {checked} files checked, 0 banned terms/paths"
    if args.compare_dir is not None:
        msg += f", 0 {args.ngram}-gram overlaps vs {args.compare_dir.name}"
    print(msg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
