#!/usr/bin/env python3
"""List paragraphs of the Results section that do not open with a \\textbf{...} header.

Usage: ./check-headers.py [paper.tex]

Silent and exit 0 when every paragraph has a header; otherwise prints
`file:line: first words` per offending paragraph and exits 1.
Paragraphs inside environments (figures, tables, answer boxes) are skipped, and so is
the introductory paragraph right after a \\subsection (an RQ's lead).
"""
from __future__ import annotations

import re
import sys

START = re.compile(r"\\section\{Experimental Results\}")
END = re.compile(r"\\section\{")
SKIP = re.compile(r"\\(sub)*section\*?\{|\\label\{|\\begin\{|\\end\{|%")


def offenders(path: str) -> list[tuple[int, str]]:
    lines = open(path, encoding="utf-8").read().split("\n")
    out: list[tuple[int, str]] = []
    inside = False
    depth = 0
    para_start: int | None = None
    after_subsection = False
    for i, raw in enumerate(lines, 1):
        line = raw.strip()
        if not inside:
            inside = bool(START.match(line))
            continue
        if END.match(line):
            break
        depth += len(re.findall(r"\\begin\{", line)) - len(re.findall(r"\\end\{", line))
        if not line:
            para_start = None
            continue
        if line.startswith("\\subsection"):
            after_subsection = True
        elif line.startswith("\\subsubsection"):
            after_subsection = False
        if depth > 0 or line.startswith("\\end{") or SKIP.match(line):
            continue
        if para_start is None:
            para_start = i
            lead, after_subsection = after_subsection, False
            if not lead and not line.startswith("\\textbf{"):
                out.append((i, line[:70]))
    return out


def main() -> int:
    path = sys.argv[1] if len(sys.argv) > 1 else "paper.tex"
    found = offenders(path)
    for n, text in found:
        print(f"{path}:{n}: {text}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
