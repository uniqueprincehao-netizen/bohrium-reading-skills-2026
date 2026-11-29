"""Index authored paragraphs from text/TeX or page-level text from a PDF."""
import argparse
from collections import Counter
import re
import subprocess
from pathlib import Path
from proof import write


def blocks(path):
    if path.suffix.lower() == ".pdf":
        try:
            import pymupdf
            with pymupdf.open(path) as doc:
                for n, page in enumerate(doc, 1):
                    groups = [b[4].strip() for b in page.get_text("blocks", sort=True) if len(b) > 6 and b[6] == 0 and b[4].strip()]
                    if not groups:
                        yield f"p{n}", ""
                    for i, text in enumerate(groups, 1):
                        yield f"p{n} block {i}", text
            return
        except ImportError:
            raw = subprocess.check_output(["pdftotext", "-enc", "UTF-8", str(path), "-"], timeout=90).decode("utf8")
            for n, page in enumerate(raw.rstrip("\f").split("\f"), 1):
                yield f"p{n}", page.strip()
            return
    if path.suffix.lower() not in (".tex", ".txt", ".md"):
        raise ValueError("Read this format with the case's parser and write anchored segments.json")
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    start = 0
    for i in range(len(lines) + 1):
        if i == len(lines) or not lines[i].strip():
            if i > start:
                yield f"L{start+1}-{i}", "\n".join(lines[start:i])
            start = i + 1


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("papers", nargs="+", type=Path)
    p.add_argument("--output", type=Path, default=Path("/app/work/segments.json"))
    a = p.parse_args()
    segments = []
    paths = list(dict.fromkeys(path.resolve() for path in a.papers))
    counts = Counter(path.name for path in paths)
    for path in paths:
        source_key = path.as_posix() if counts[path.name] > 1 else path.name
        for location, source in blocks(path):
            segments.append({"id": f"{source_key}@{location}", "document": str(path), "location": location, "source": source})
    write(a.output, segments)
