#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lex.py -- LaTeX manuscript harness: scan, audit, build, triage, verify, package.

Stdlib only (Python 3.8+). Every subcommand prints one compact JSON document on
stdout so an agent can act on it in a single tool call instead of paging through
a multi-megabyte .log.

Subcommands
    doctor                        what TeX/font/PDF tooling actually exists here
    scan ROOT                     project inventory: main file, engine, template, bib, assets
    audit ROOT                    static checks that need no compile (refs, cites, braces, tables)
    build ROOT                    multi-pass compile + structured triage of .log
    pdf FILE                      page count and extracted text of a produced PDF
    contract CASE.json            print the output_contract fields a case demands
    result CASE.json ROOT         seed/patch result.json with every contract field
    verify ROOT [--case CASE.json] final acceptance gate (compile clean, fields filled, evidence present)

Design notes
    * Compiles with -file-line-error so every diagnostic carries file:line.
    * Keeps going past the first error (nonstopmode) and classifies cascades, so a
      single pass yields a fix batch instead of one error at a time.
    * Never claims success on exit code alone: success requires a PDF on disk,
      zero errors, and zero unresolved references/citations.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

VERSION = "1.2.0"

# --------------------------------------------------------------------------- #
# Toolchain
# --------------------------------------------------------------------------- #

ENGINE_BINARIES = {
    "pdflatex": "pdflatex",
    "xelatex": "xelatex",
    "lualatex": "lualatex",
    "latex": "latex",
    "tectonic": "tectonic",
}
AUX_BINARIES = ["bibtex", "biber", "latexmk", "makeindex", "biber8", "pdftotext", "fc-list", "kpsewhich"]


def which(name):
    return shutil.which(name)


def decode(data):
    """TeX logs are bytes; be liberal about encodings."""
    if isinstance(data, str):
        return data
    for enc in ("utf-8-sig", "cp936", "latin-1"):
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", "replace")


def tex_env():
    """TeX hard-wraps log lines at 79 chars, which splits messages mid-word and
    defeats every regex. Raising max_print_line/error_line keeps one diagnostic
    on one line, so file:line:message can be parsed reliably."""
    env = os.environ.copy()
    env.update({  # TeX engines only (not bibtex/biber, which bound these values)
        "max_print_line": "100000",
        "error_line": "254",
        "half_error_line": "238",
        "MAX_PRINT_LINE": "100000",
        "ERROR_LINE": "254",
        "TEXMFOUTPUT": env.get("TEXMFOUTPUT", ""),
    })
    return env


def unwrap_log(text):
    """Join continuation lines from logs produced without max_print_line.

    TeX breaks a long message mid-word without a hyphen, so a broken word must be
    rejoined with no space; a genuinely new line keeps its space.
    """
    out = []
    for line in text.split("\n"):
        if out:
            prev = out[-1]
            wrapped = (len(prev.rstrip()) >= 78 and prev.rstrip()
                       and prev.rstrip()[-1] not in ".!?)]}'" and line and line[0].islower()
                       and not line.startswith(("l.", "(", "Overfull", "Underfull", "Missing character", "LaTeX Warning", "Package ")))
            if wrapped:
                out[-1] = prev.rstrip() + line
                continue
        out.append(line)
    return "\n".join(out)


def run(cmd, cwd=None, timeout=300, env=None):
    """Run a command, return (rc, combined_output, seconds). Never raises."""
    started = time.time()
    try:
        p = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            env=env,
        )
        return p.returncode, decode(p.stdout), time.time() - started
    except subprocess.TimeoutExpired as exc:
        out = decode(exc.stdout or b"")
        return 124, out + "\n[lex] TIMEOUT after %ss\n" % timeout, time.time() - started
    except FileNotFoundError:
        return 127, "[lex] command not found: %s\n" % cmd[0], time.time() - started
    except OSError as exc:
        return 126, "[lex] OS error: %s\n" % exc, time.time() - started


def engine_version(binary):
    p = which(binary)
    if not p:
        return None
    rc, out, _ = run([p, "--version"], timeout=25)
    first = (out.splitlines() or [""])[0].strip()
    m = re.search(r"(TeX Live \d{4}|MiKTeX[^)]*|tectonic[^\n]*)", out, re.I)
    return {"path": p, "version_line": first, "distribution": m.group(1) if m else None}


def doctor():
    engines = {}
    for name, binary in ENGINE_BINARIES.items():
        info = engine_version(binary)
        if info:
            engines[name] = info
    aux = {}
    for name in AUX_BINARIES:
        p = which(name)
        if p:
            aux[name] = p

    # CJK fonts: ctex falls back to Fandol when no system font is named.
    cjk = {"fandol_bundled": False, "system_families": [], "fc_list": bool(which("fc-list"))}
    kp = which("kpsewhich")
    if kp:
        rc, out, _ = run([kp, "FandolSong-Regular.otf"], timeout=25)
        cjk["fandol_bundled"] = bool(out.strip()) and rc == 0
    if which("fc-list"):
        rc, out, _ = run(["fc-list", ":lang=zh", "family"], timeout=30)
        fams = sorted({ln.split(",")[0].strip() for ln in out.splitlines() if ln.strip()})
        cjk["system_families"] = fams[:25]

    preferred = None
    for cand in ("xelatex", "lualatex", "pdflatex", "tectonic"):
        if cand in engines:
            preferred = cand
            break

    return {
        "ok": bool(engines),
        "version": VERSION,
        "engines": engines,
        "preferred_engine": preferred,
        "tools": aux,
        "cjk": cjk,
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "notes": [] if engines else ["No TeX engine found. Cannot compile; report this instead of guessing."],
    }


# --------------------------------------------------------------------------- #
# Error taxonomy: signature -> class -> root cause -> one-line fix
# --------------------------------------------------------------------------- #

ERROR_RULES = [
    # --- missing files -----------------------------------------------------
    (r"File [`'\"]([^'\"]+)[`'\"] not found", "missing_file",
     "A file the document asks for does not exist in the compile directory.",
     "Provide the file, fix the path, or drop the dependency. See references/errors.md#missing_file."),
    (r"I can't find file", "missing_file",
     "TeX cannot locate the file named just before this message.",
     "Check the filename, working directory and TEXINPUTS; run from the main file's directory."),
    (r"Cannot determine size of graphic", "bad_graphic",
     "Graphic format has no bounding box (EPS without bb, or a truncated file).",
     "Convert to PDF/PNG, or wrap EPS with epstopdf + \\usepackage{graphicx}."),
    # --- commands / packages ----------------------------------------------
    (r"Undefined control sequence", "undefined_command",
     "A macro is unknown: typo, missing \\usepackage, or used outside its environment.",
     "Load the providing package or fix the spelling; see the command->package table."),
    (r"LaTeX Error: Environment (\S+) undefined", "env_undefined",
     "The environment is not defined by any loaded package.",
     "Load the package that defines it (table/formula/algorithm recipes)."),
    (r"LaTeX Error: \\begin\{(\w+\*?)\} on input line \d+ ended by \\end\{(\w+\*?)\}", "env_mismatch",
     "\\begin and \\end names differ (often a missing \\end earlier in the file).",
     "Match the pair; check nesting order of the enclosing environments."),
    (r"Option clash for package (\S+)", "option_clash",
     "The same package is loaded twice with different options.",
     "Merge all options into the first load, or use \\PassOptionsToPackage before \\documentclass."),
    (r"Command \\(\w+) already defined", "cmd_conflict",
     "A macro is defined twice, or clashes with a class/package macro.",
     "Use \\renewcommand / \\providecommand, or rename; check for a duplicated \\newcommand."),
    (r"LaTeX Error: Command \\(\w+) invalid in math mode|invalid in math mode", "math_mode",
     "A text-only command was used inside math.",
     "Wrap in \\text{...} (amsmath) or move it outside the math environment."),
    (r"Extra \}, or forgotten \$", "math_mode",
     "A group closed inside math, or a $ is missing: the paragraph is half in math mode.",
     "Find the unclosed math or the stray }; the real cause is usually the line above."),
    (r"allowed only in math mode", "math_mode",
     "A math-only command appears in text mode.",
     "Wrap it in $...$ or \\[...\\]."),
    (r"LaTeX Error: Missing \\begin\{document\}", "structure",
     "Typeset material appears before \\begin{document} (stray text in the preamble).",
     "Move the text after \\begin{document}, or comment it out."),
    # --- math --------------------------------------------------------------
    (r"Missing \$ inserted", "math_mode",
     "A math-only token (_ ^ \\alpha \\frac ...) or unescaped _ ^ # & appears in text mode.",
     "Wrap in math mode, or escape as \\_ \\^ \\# \\&. See errors.md#math_mode."),
    (r"Double subscript", "math_syntax",
     "Two subscripts on one atom: x_a_b.",
     "Brace it: x_{a_b}, or x_{a,b}."),
    (r"Double superscript", "math_syntax",
     "Two superscripts on one atom: x^2^3.",
     "Brace it: x^{2^3} or x^{2,3}."),
    (r"Missing \{ inserted", "math_syntax",
     "A subscript/superscript is malformed or a brace is missing nearby.",
     "Brace every multi-token script; check the line above for an unbalanced brace."),
    (r"Misplaced alignment tab character &", "table_syntax",
     "& used outside a tabular/align, or unescaped in running text.",
     "Escape as \\& in text; use & only inside alignment environments."),
    (r"Extra alignment tab has been changed to \\cr", "table_syntax",
     "More & cells than the column spec declares.",
     "Add columns to the preamble, or drop/merge the extra &."),
    (r"LaTeX Error: \\caption outside float", "float_syntax",
     "\\caption used outside figure/table (often a missing environment or a \\captionof need).",
     "Move it inside the float, or use \\captionof{figure}{...} (caption package)."),
    (r"No \\author given|No \\title given", "template_field",
     "A mandatory metadata field of the class is empty.",
     "Fill \\title/\\author/\\date as the class requires."),
    # --- braces / arguments ------------------------------------------------
    (r"Missing \} inserted", "brace_imbalance",
     "A closing brace is missing, so TeX closed the group at the wrong place.",
     "Balance braces; a common cause is \\newcommand with a wrong arity or an unclosed \\text{."),
    (r"Too many \}'s", "brace_imbalance",
     "One closing brace too many.",
     "Remove the extra }; check \\left/\\right and \\text{} pairs."),
    (r"Runaway argument", "brace_imbalance",
     "A macro argument was never closed -- TeX read to the end of the paragraph/file.",
     "Find the unclosed { after the last macro named in the message."),
    (r"Paragraph ended before \\\S+ was complete", "brace_imbalance",
     "A command's argument ran into a blank line without closing.",
     "Add the missing } and avoid blank lines inside arguments."),
    (r"Argument of \\\S+ has an extra \}", "brace_imbalance",
     "One } too many for that macro's argument.",
     "Remove the stray brace; check nested \\text{}/\\textbf{}."),
    (r"Use of \\\S+ doesn't match its definition", "macro_misuse",
     "A macro was called with the wrong argument shape (e.g. \\section*[..]{..} misuse).",
     "Read the macro's signature in errors.md and call it as documented."),
    (r"Missing number, treated as zero", "macro_misuse",
     "A length or counter argument is not a number (missing unit, empty optional arg).",
     "Give a unit (2cm, 0.5\\textwidth) or remove the empty optional argument."),
    (r"Illegal unit of measure", "macro_misuse",
     "A length has no unit or a bad one.",
     "Use pt/cm/mm/em/\\textwidth; never a bare number."),
    (r"LaTeX Error: Something's wrong--perhaps a missing \\item", "list_syntax",
     "List content appears before the first \\item, or a list environment is malformed.",
     "Add \\item, or move the text inside the list."),
    (r"There's no line here to end|LaTeX Error: \\\\", "layout",
     "\\\\ used where no line can be broken (start of a paragraph or inside a box).",
     "Remove the \\\\ or use \\par / \\newline."),
    # --- encoding / fonts --------------------------------------------------
    (r"Unicode character (.+?) not set up for use with LaTeX", "encoding",
     "pdflatex hit a non-ASCII character it cannot map.",
     "Compile with xelatex (recommended) or map the character; see errors.md#encoding."),
    (r"Package inputenc Error", "encoding",
     "The input file is not valid for the declared input encoding.",
     "Save as UTF-8; for CJK or non-Latin text switch to xelatex + ctex/fontspec."),
    (r"Invalid UTF-8 byte", "encoding",
     "The .tex file contains bytes that are not valid UTF-8.",
     "Re-save the file as UTF-8 (no BOM), or declare the real encoding."),
    (r"The font \"?([^\"]+)\"? cannot be found|cannot be found", "font_missing",
     "XeLaTeX/LuaLaTeX cannot resolve the requested font on this machine.",
     "Switch to a font that exists (Fandol for CJK, Latin Modern for Latin) or install it; see errors.md#font_missing."),
    (r"Font \\?\S*[^\s]*=?\S+ at [\d.]+pt not loadable|not loadable: Metric|not loadable", "font_missing",
     "The font could not be loaded, so TeX substituted a fallback (which usually lacks CJK glyphs).",
     "Declare a font that exists on this machine; for Chinese use Fandol or Noto via ctex/fontspec."),
    (r"Missing character: There is no", "glyph_missing",
     "The font has no glyph for that character; the PDF will show a blank.",
     "Change the character or the font, or use a fallback font for that script."),
    # --- references / citations -------------------------------------------
    (r"Reference [`'\"]([^'\"]+)[`'\"] on page .* undefined|LaTeX Warning: Reference", "ref_undefined",
     "\\ref targets a label that does not exist (yet), or a rerun is needed.",
     "Define \\label{...} after \\caption/\\section, then recompile twice; check the key spelling."),
    (r"Citation [`'\"]([^'\"]+)[`'\"] .*undefined|Package natbib Warning: Citation", "cite_undefined",
     "\\cite key is absent from the .bib/.bbl, or BibTeX has not run.",
     "Add the entry to the .bib, run bibtex/biber, then recompile twice."),
    (r"Package biblatex Error: File '([^']+)\.bbl' not created", "bib_not_run",
     "biblatex needs Biber output that does not exist.",
     "Run: biber <jobname> then recompile xelatex twice."),
    (r"There were undefined references", "ref_undefined",
     "Cross-references did not resolve -- labels missing or a pass short.",
     "Recompile (LaTeX needs 2-3 passes); if it persists, a label is genuinely missing."),
    (r"Label\(s\) may have changed", "rerun",
     "Cross-reference numbers changed; one more pass is required.",
     "Run one more compile pass (the harness does this automatically)."),
    # --- capacity / fatal --------------------------------------------------
    (r"TeX capacity exceeded", "capacity",
     "Recursion or a runaway argument exhausted TeX memory (input stack, macro depth).",
     "Find the self-referencing macro or unclosed group; see errors.md#capacity."),
    (r"Emergency stop", "fatal",
     "TeX aborted. The real cause is the error immediately above this line.",
     "Fix the preceding error; this line is a symptom, not the cause."),
    (r"Fatal error occurred", "fatal",
     "The engine could not continue (often a missing format or a broken .aux).",
     "Read the first error above; delete stale .aux/.bbl if the file is corrupt."),
    (r"No pages of output", "fatal",
     "Nothing was typeset -- empty document body or an aborted run.",
     "Check \\begin{document}...\\end{document} has content and the run was not aborted."),
    (r"Dimension too large", "numeric",
     "A length overflowed (often a scaling factor or \\resizebox to an absurd size).",
     "Reduce the dimension; cap \\resizebox at \\textwidth."),
]

# command -> package that provides it (for the most common undefined-command hits)
COMMAND_PACKAGES = {
    "bm": "bm", "text": "amsmath", "textnormal": "amsmath", "dfrac": "amsmath", "tfrac": "amsmath",
    "boldsymbol": "amsmath", "eqref": "amsmath", "DeclareMathOperator": "amsmath", "boxed": "amsmath",
    "toprule": "booktabs", "midrule": "booktabs", "bottomrule": "booktabs", "cmidrule": "booktabs",
    "multirow": "multirow", "multicolumn": "(core LaTeX)", "makecell": "makecell", "thead": "makecell",
    "SI": "siunitx", "si": "siunitx", "num": "siunitx", "qty": "siunitx", "unit": "siunitx",
    "ang": "siunitx", "sisetup": "siunitx", "pm": "siunitx",
    "checkmark": "amssymb", "mathbb": "amssymb", "mathfrak": "amssymb", "textbackslash": "(core LaTeX)",
    "hl": "soul", "st": "soul", "ul": "soul",
    "todo": "todonotes", "missingfigure": "todonotes",
    "includegraphics": "graphicx", "rotatebox": "graphicx", "resizebox": "graphicx", "scalebox": "graphicx",
    "subfloat": "subfig", "subfigure": "subfigure (deprecated; prefer subcaption)",
    "captionof": "caption", "captionstyle": "caption",
    "mathbbm": "bbm", "nicefrac": "units", "unitfrac": "units",
    "cref": "cleveref", "Cref": "cleveref",
    "url": "hyperref or url", "href": "hyperref", "hypersetup": "hyperref", "texorpdfstring": "hyperref",
    "tikzpicture": "tikz", "draw": "tikz", "node": "tikz", "usetikzlibrary": "tikz",
    "lstinputlisting": "listings", "lstset": "listings", "lstlisting": "listings",
    "SetAlgoLined": "algorithm2e", "KwIn": "algorithm2e", "KwOut": "algorithm2e", "For": "algorithm2e",
    "State": "algorithmicx/algpseudocode", "Require": "algorithmic/algpseudocode",
    "SetKwInOut": "algorithm2e", "eIf": "algorithm2e",
    "FloatBarrier": "placeins", "textcolor": "xcolor", "colorbox": "xcolor", "definecolor": "xcolor",
    "multirowcell": "makecell", "rowcolor": "colortbl (via xcolor[table])",
    "cellcolor": "colortbl (via xcolor[table])",
    "keywords": "(not defined by article/ctexart: use \\begin{keywords}...\\end{keywords} or a manual line)",
    "keyword": "(not defined by article/ctexart)",
    "setlength": "(core LaTeX)", "vspace": "(core LaTeX)", "hspace": "(core LaTeX)",
}


def classify(msg):
    """Map an error message to (class, cause, fix)."""
    for pattern, cls, cause, fix in ERROR_RULES:
        if re.search(pattern, msg, re.I):
            return cls, cause, fix
    if "Warning" in msg:
        return "warning_as_error", "A warning was escalated (or the package treats it as an error).", "Read the message; fix the underlying warning."
    return "unclassified", "Unrecognised diagnostic.", "Open the cited line in .lex/build.log and read the 3 lines above it."


def refine(error, root):
    """Add filesystem-aware advice and capture the offending token."""
    # read the real source line first: it is what the advice is derived from
    src = read_source_line(root, error.get("file"), error.get("line"))
    if src:
        error["source"] = src
    msg = error["message"]
    cls = error["class"]
    extra = []
    if cls == "missing_file":
        m = re.search(r"File [`'\"]([^'\"]+)[`'\"] not found", msg) or re.search(r"can't find file [`'\"]([^'\"]+)[`'\"]?", msg)
        name = m.group(1) if m else ""
        error["missing"] = name
        lower = name.lower()
        if lower.endswith(".sty"):
            extra.append("Install the package or remove the \\usepackage. Check with: kpsewhich %s" % name)
        elif lower.endswith(".cls"):
            extra.append("The document class (journal template) is absent -- this is a hard stop; report it, do not fake it.")
        elif lower.endswith(".bib"):
            extra.append("Point \\bibliography at the real file, or create the .bib with the cited keys.")
        elif lower.endswith((".png", ".jpg", ".jpeg", ".pdf", ".eps")):
            extra.append("Fix the figure path/extension. Try: find %s -iname '%s*'" % (root, Path(name).stem))
        elif lower.endswith((".bbl", ".aux", ".toc", ".lof")):
            extra.append("Intermediate file missing -- run bibtex/biber or recompile from scratch.")
    if cls == "undefined_command":
        tok = error.get("source") or error.get("line_text") or ""
        # TeX names the unknown macro in "<recently read> \foo" or after l.NN; trust that first
        ctx = re.findall(r"\\([A-Za-z@]+)", (error.get("detail") or "") + " " + (error.get("line_text") or ""))
        src = [c for c in re.findall(r"\\([A-Za-z@]+)", tok or "")
               if c not in ("begin", "end", "label", "caption", "centering", "toprule", "bottomrule", "midrule")
               or c in COMMAND_PACKAGES]
        cm = [c for c in ctx if c in COMMAND_PACKAGES] or ctx[:1] or src
        if cm:
            cand = [c for c in cm if c in COMMAND_PACKAGES]
            if cand:
                pkg = COMMAND_PACKAGES[cand[0]]
                if pkg.startswith("("):
                    extra.append("\\%s %s" % (cand[0], pkg.strip("()")))
                else:
                    extra.append("\\%s -> \\usepackage{%s}" % (cand[0], pkg))
            else:
                extra.append("Unknown \\%s: typo, a macro defined later than its first use, or text used in math." % cm[0])
    if cls == "math_mode":
        tok = error.get("source") or error.get("line_text") or ""
        bare = re.sub(r"\$[^$]*\$", " ", tok)
        macro = re.search(r"\\(mu|alpha|beta|gamma|delta|sigma|lambda|Phi|Delta|sum|prod|frac|times|"
                          r"cdot|leq|geq|neq|approx|infty|partial|int|sqrt|hat|bar|mathbf|mathrm)(?![A-Za-z])", bare)
        under = re.search(r"(?<!\\)[_^]", bare)
        amp = re.search(r"(?<!\\)[&#]", bare)
        if macro:
            extra.append("\\%s on this line is a math macro and needs $...$ around it." % macro.group(1))
        elif under:
            extra.append("Replace the bare %s: use \\%s in text, or $..._{...}$ when it is a subscript."
                         % (under.group(0), under.group(0)))
        elif amp:
            extra.append("A bare %s in running text must be written \\%s." % (amp.group(0), amp.group(0)))
    if cls == "font_missing":
        extra.append("Probe available fonts: fc-list :lang=zh family | head; kpsewhich FandolSong-Regular.otf")
    if cls == "encoding":
        extra.append("Rerun with --engine xelatex (the harness does this automatically when CJK is detected).")
    if extra:
        error["advice"] = extra
    return error


def read_source_line(root, rel, line):
    if not rel or not line:
        return None
    try:
        p = Path(rel)
        if not p.is_absolute():
            p = Path(root) / rel
        if not p.exists():
            return None
        with open(p, "r", encoding="utf-8", errors="replace") as fh:
            rows = fh.readlines()
        idx = int(line) - 1
        if not (0 <= idx < len(rows)):
            return None
        return rows[idx].rstrip("\n")[:240]
    except OSError:
        return None


# --------------------------------------------------------------------------- #
# Project discovery
# --------------------------------------------------------------------------- #

TEX_EXTS = {".tex", ".ltx"}
SKIP_DIRS = {".git", ".lex", "node_modules", "__pycache__", "output", ".cache"}


def tex_files(root, include_build=False):
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS or (include_build and d == "output")]
        for fn in filenames:
            if Path(fn).suffix.lower() in TEX_EXTS:
                out.append(Path(dirpath) / fn)
    return sorted(out, key=lambda p: (len(p.parts), str(p)))


def read_text(path, limit=None):
    try:
        data = Path(path).read_bytes()
    except OSError:
        return ""
    if limit:
        data = data[:limit]
    text = decode(data)
    return text.replace("\r\n", "\n")


def find_main(root):
    """Pick the main .tex: documentclass present, not itself \\input-ed by another."""
    candidates = []
    for p in tex_files(root):
        head = read_text(p, 200000)
        if re.search(r"\\documentclass", head):
            candidates.append(p)
    if not candidates:
        return None, []
    inputs = set()
    for p in tex_files(root):
        for m in re.finditer(r"\\(?:input|include|subfile)\{([^}]+)\}", read_text(p, 400000)):
            name = m.group(1).strip()
            if not name.lower().endswith(".tex"):
                name += ".tex"
            inputs.add(Path(name).name)
    top = [c for c in candidates if c.name not in inputs] or candidates
    top.sort(key=lambda p: (-len(read_text(p, 400000)), len(p.parts)))
    return top[0], [str(c.relative_to(root)) for c in candidates]


def detect_engine(root, main):
    """Return (engine, confidence, reasons)."""
    text = read_text(main, 400000)
    reasons = []
    magic = re.search(r"%\s*!TEX\s+(?:TS-)?program\s*=\s*(\w+)", text, re.I)
    if magic:
        return magic.group(1).lower(), "high", [f"magic comment % !TEX program = {magic.group(1)}"]

    joined = text
    # pull in subfiles for package detection
    for m in re.finditer(r"\\(?:input|include)\{([^}]+)\}", text):
        name = m.group(1).strip()
        if not name.lower().endswith(".tex"):
            name += ".tex"
        p = main.parent / name
        if not p.exists():
            p = Path(root) / name
        if p.exists():
            joined += "\n" + read_text(p, 200000)

    has_cjk = bool(re.search(r"[\u4e00-\u9fff]", joined))
    if re.search(r"\\documentclass(\[[^\]]*\])?\{(ctexart|ctexrep|ctexbook|ctexbeamer)\}", joined):
        return "xelatex", "high", reasons + ["ctex document class"]
    if re.search(r"\\usepackage(\[[^\]]*\])?\{(ctex|xeCJK|ctexcap)\}", joined):
        return "xelatex", "high", reasons + ["ctex/xeCJK package"]
    if re.search(r"\\usepackage(\[[^\]]*\])?\{(fontspec|unicode-math|polyglossia)\}", joined):
        return "xelatex", "high", reasons + ["fontspec/unicode-math/polyglossia"]
    if re.search(r"\\usepackage(\[[^\]]*\])?\{(luatexja|luacode)\}", joined):
        return "lualatex", "high", reasons + ["luatexja"]
    if has_cjk:
        reasons.append("CJK text present but no CJK package detected")
        return "xelatex", "medium", reasons
    if re.search(r"\\usepackage(\[[^\]]*\])?\{(pstricks|pst-|psfrag)", joined):
        return "latex", "medium", reasons + ["pstricks needs latex+dvips (unsupported here; convert figures)"]
    if re.search(r"\\usepackage(\[[^\]]*\])?\{(iftex)\}", joined):
        if re.search(r"\\ifXeTeX", joined):
            return "xelatex", "medium", reasons + ["\\ifXeTeX branch"]
        if re.search(r"\\ifLuaTeX", joined):
            return "lualatex", "medium", reasons + ["\\ifLuaTeX branch"]
    return "pdflatex", "medium", reasons + ["default for plain Latin documents"]


TEMPLATE_FAMILIES = [
    ("elsarticle", r"\\documentclass(\[[^\]]*\])?\{elsarticle\}", "Elsevier elsarticle",
     ["title", "author", "abstract", "keyword", "journal"]),
    ("IEEEtran", r"\\documentclass(\[[^\]]*\])?\{IEEEtran\}", "IEEEtran",
     ["title", "author", "abstract", "IEEEkeywords", "markboth"]),
    ("acmart", r"\\documentclass(\[[^\]]*\])?\{acmart\}", "ACM acmart",
     ["title", "author", "abstract", "keywords", "CCSXML"]),
    ("llncs", r"\\documentclass(\[[^\]]*\])?\{(llncs|svjour\w*|svmono)\}", "Springer LNCS/Springer Nature",
     ["title", "author", "institute", "abstract", "keywords"]),
    ("sn-jnl", r"\\documentclass(\[[^\]]*\])?\{sn-jnl\}", "Springer Nature sn-jnl",
     ["title", "author", "abstract", "keywords", "jel"]),
    ("revtex", r"\\documentclass(\[[^\]]*\])?\{(revtex4-2|revtex4|aip)\}", "APS/AIP RevTeX",
     ["title", "author", "abstract", "pacs"]),
    ("ctexart", r"\\documentclass(\[[^\]]*\])?\{(ctexart|ctexrep|ctexbook)\}", "CTeX Chinese article",
     ["title", "author", "date", "abstract", "keywords"]),
    ("article", r"\\documentclass(\[[^\]]*\])?\{(article|report|book|scrartcl)\}", "generic article",
     ["title", "author", "abstract"]),
]
REQUIRED_PATTERNS = {
    "title": r"\\title\s*[\[{]",
    "author": r"\\author\s*[\[{]",
    "abstract": r"\\begin\{abstract\}|\\abstract\s*\{",
    "keyword": r"\\keywords?\s*[\[{]|\\begin\{keywords?\}|\\keyword\s*[\[{]",
    "journal": r"\\journal\s*[\[{]",
    "IEEEkeywords": r"\\begin\{IEEEkeywords\}",
    "markboth": r"\\markboth",
    "institute": r"\\institute\s*[\[{]|\\affil",
    "CCSXML": r"\\begin\{CCSXML\}|\\ccsdesc",
    "pacs": r"\\pacs",
    "jel": r"\\jel",
    "date": r"\\date\s*[\[{]",
}


def scan(root):
    root = Path(root).resolve()
    main, all_mains = find_main(root)
    if main is None:
        return {"ok": False, "root": str(root), "error": "No .tex file with \\documentclass found.",
                "tex_files": [str(p.relative_to(root)) for p in tex_files(root)][:40]}

    text = read_text(main, 800000)
    engine, confidence, reasons = detect_engine(root, main)

    family, family_name, required = "unknown", "unknown template", []
    for key, pattern, name, req in TEMPLATE_FAMILIES:
        if re.search(pattern, text):
            family, family_name, required = key, name, req
            break
    class_match = re.search(r"\\documentclass(\[[^\]]*\])?\{([^}]+)\}", text)
    doc_class = class_match.group(2) if class_match else None
    class_options = (class_match.group(1) or "").strip("[]") if class_match else ""
    missing_fields = []
    for field in required:
        pat = REQUIRED_PATTERNS.get(field)
        if pat and not re.search(pat, text):
            missing_fields.append(field)

    packages = re.findall(r"\\usepackage(\[[^\]]*\])?\{([^}]+)\}", text)
    pkg_list = []
    for opts, names in packages:
        for n in names.split(","):
            n = n.strip()
            if n:
                pkg_list.append({"name": n, "options": (opts or "").strip("[]")})

    bib = {
        "engine": None, "files": [], "missing": [],
        "bibliography": re.findall(r"\\bibliography\{([^}]+)\}", text),
        "addbibresource": re.findall(r"\\addbibresource(?:\[[^\]]*\])?\{([^}]+)\}", text),
        "style": re.findall(r"\\bibliographystyle\{([^}]+)\}", text),
    }
    bib["engine"] = "biber" if re.search(r"\\usepackage(\[[^\]]*\])?\{biblatex\}", text) else ("bibtex" if bib["bibliography"] else None)
    for group in bib["bibliography"] + bib["addbibresource"]:
        for name in group.split(","):
            name = name.strip()
            if not name:
                continue
            p = (main.parent / name)
            if not p.suffix:
                p = p.with_suffix(".bib")
            if p.exists():
                bib["files"].append(str(p.relative_to(root)))
            else:
                bib["missing"].append(name)

    # include tree
    includes, missing_includes = [], []
    for m in re.finditer(r"\\(?:input|include|subfile)\{([^}]+)\}", text):
        name = m.group(1).strip()
        cand = name if name.lower().endswith(".tex") else name + ".tex"
        p = main.parent / cand
        if p.exists():
            includes.append(cand)
        else:
            missing_includes.append(cand)

    gfx = re.findall(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}", text)
    for inc in includes:
        gfx += re.findall(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}", read_text(main.parent / inc, 400000))
    graphicspath = re.findall(r"\\graphicspath\{([^}]*)\}", text)
    search_dirs = [main.parent] + [main.parent / p.strip().strip("{}").rstrip("/") for gp in graphicspath for p in gp.split("}") if p.strip()]
    missing_gfx, found_gfx = [], []
    for g in gfx:
        g = g.strip()
        hit = None
        base = Path(g)
        for d in search_dirs:
            for cand in ([d / base] if base.suffix else [d / (g + e) for e in (".pdf", ".png", ".jpg", ".jpeg", ".eps")] + [d / base]):
                if cand.exists():
                    hit = cand
                    break
            if hit:
                break
        if hit:
            found_gfx.append({"ref": g, "path": str(hit.relative_to(root))})
        else:
            missing_gfx.append(g)

    count = lambda pat: len(re.findall(pat, text))
    stats = {
        "sections": count(r"\\(?:section|chapter)\*?\{"),
        "figures": count(r"\\begin\{figure\*?\}"),
        "tables": count(r"\\begin\{table\*?\}"),
        "equations": count(r"\\begin\{(?:equation|align|gather|multline)\*?\}"),
        "cites": count(r"\\[cC]ite[a-zA-Z]*\{"),
        "labels": count(r"\\label\{"),
        "refs": count(r"\\(?:ref|eqref|autoref|cref|Cref|pageref)\{"),
        "words": len(re.findall(r"[A-Za-z\u4e00-\u9fff]{2,}", text)),
        "todo_markers": count(r"\\todo\{|TODO|FIXME|XXX"),
    }

    return {
        "ok": True,
        "root": str(root),
        "main": str(main.relative_to(root)),
        "main_abs": str(main),
        "other_mains": [m for m in all_mains if m != str(main.relative_to(root))],
        "engine": engine,
        "engine_confidence": confidence,
        "engine_reasons": reasons,
        "documentclass": doc_class,
        "class_options": class_options,
        "template_family": family,
        "template_name": family_name,
        "template_required": required,
        "template_missing_fields": missing_fields,
        "packages": pkg_list,
        "bib": bib,
        "includes": includes,
        "missing_includes": missing_includes,
        "graphics": {"found": found_gfx, "missing": missing_gfx},
        "stats": stats,
        "files": [str(p.relative_to(root)) for p in tex_files(root)],
    }


# --------------------------------------------------------------------------- #
# Static audit (no compile)
# --------------------------------------------------------------------------- #

def strip_comments(text):
    out = []
    for line in text.split("\n"):
        idx, cut = 0, len(line)
        while True:
            j = line.find("%", idx)
            if j < 0:
                break
            k, backslashes = j - 1, 0
            while k >= 0 and line[k] == "\\":
                backslashes += 1
                k -= 1
            if backslashes % 2 == 0:
                cut = j
                break
            idx = j + 1
        out.append(line[:cut])
    return "\n".join(out)


VERBATIM_ENVS = ("verbatim", "verbatim*", "lstlisting", "minted", "comment", "filecontents")


def strip_verbatim(text):
    for env in VERBATIM_ENVS:
        text = re.sub(r"\\begin\{%s\*?\}.*?\\end\{%s\*?\}" % (re.escape(env), re.escape(env)),
                      " ", text, flags=re.S)
    return text


def parse_bib_keys(path):
    text = read_text(path, 2000000)
    keys = []
    for m in re.finditer(r"@(\w+)\s*\{([^,]*),", text):
        entry_type = m.group(1).lower()
        if entry_type in ("comment", "string", "preamble"):
            continue
        keys.append(m.group(2).strip())
    return keys


def _loc(root, path, line):
    try:
        return "%s:%d" % (Path(path).relative_to(root).as_posix(), line)
    except ValueError:
        return "%s:%d" % (path, line)


def stats_all(root, info):
    """Counts across the main file and every \\input subfile that exists."""
    main = Path(info["main_abs"])
    files = [main] + [main.parent / inc for inc in info["includes"] if (main.parent / inc).exists()]
    text = "\n".join(read_text(p, 2000000) for p in files if p.exists())
    n = lambda pat: len(re.findall(pat, text))
    return {
        "files": len([p for p in files if p.exists()]),
        "sections": n(r"\\(?:section|chapter|subsection)\*?\{"),
        "figures": n(r"\\begin\{figure\*?\}"),
        "tables": n(r"\\begin\{table\*?\}"),
        "equations": n(r"\\begin\{(?:equation|align|gather|multline|eqnarray)\*?\}"),
        "cites": n(r"\\[cC]ite[a-zA-Z]*\{"),
        "labels": n(r"\\label\{"),
        "refs": n(r"\\(?:ref|eqref|autoref|cref|Cref|pageref)\{"),
        "words": len(re.findall(r"[A-Za-z\u4e00-\u9fff]{2,}", text)),
        "todo_markers": n(r"\\todo\{|\bTODO\b|\bFIXME\b"),
    }


def _index_labels(clean_per_file, root):
    """label -> (relpath, line) and ref list with locations."""
    labels, refs = {}, []
    for p, text in clean_per_file.items():
        for i, line in enumerate(text.split("\n"), 1):
            for m in re.finditer(r"\\label\{([^}]*)\}", line):
                labels.setdefault(m.group(1).strip(), []).append(_loc(root, p, i))
            for m in re.finditer(r"\\(ref|eqref|autoref|cref|Cref|pageref)\{([^}]*)\}", line):
                refs.append({"cmd": m.group(1), "key": m.group(2).strip(), "at": _loc(root, p, i)})
    return labels, refs


def audit(root):
    root = Path(root).resolve()
    info = scan(root)
    if not info.get("ok"):
        return info
    main = Path(info["main_abs"])
    findings = []

    def add(level, check, detail, fix, at=None):
        item = {"level": level, "check": check, "detail": detail, "fix": fix}
        if at:
            item["at"] = at
        findings.append(item)

    files = [main] + [main.parent / inc for inc in info["includes"] if (main.parent / inc).exists()]
    files = [f for f in files if f.exists()]
    raw = {p: read_text(p, 2000000) for p in files}
    clean = {p: strip_verbatim(strip_comments(t)) for p, t in raw.items()}
    raw_all = "\n".join(raw.values())
    clean_all = "\n".join(clean.values())

    # ---- 1. structural: braces and environments, per file -------------------
    for p, text in clean.items():
        depth, first_negative = 0, None
        for i, line in enumerate(text.split("\n"), 1):
            for ch in line:
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth < 0 and first_negative is None:
                        first_negative = i
        if depth != 0:
            add("error", "brace_balance",
                "Unbalanced braces: net %+d in this file%s." % (depth, ", first stray } at line %d" % first_negative if first_negative else ""),
                "Balance { and }; frequent causes: \\newcommand with wrong arity, unclosed \\text{ or \\textbf{.",
                _loc(root, p, first_negative or 1))
        begins = re.findall(r"\\begin\{(\w+\*?)\}", text)
        ends = re.findall(r"\\end\{(\w+\*?)\}", text)
        if sorted(begins) != sorted(ends):
            from collections import Counter
            only_b = dict(Counter(begins) - Counter(ends))
            only_e = dict(Counter(ends) - Counter(begins))
            add("error", "env_balance",
                "Environment mismatch: unclosed %s; unmatched \\end %s." % (only_b or "{}", only_e or "{}"),
                "Add the missing \\end (or delete the stray one); check nesting order.",
                _loc(root, p, 1))

    # ---- 2. cross-references -------------------------------------------------
    labels, refs = _index_labels(clean, root)
    dup = {k: v for k, v in labels.items() if len(v) > 1}
    if dup:
        add("error", "duplicate_label",
            "Label defined more than once: %s." % "; ".join("%s at %s" % (k, ", ".join(v)) for k, v in list(dup.items())[:6]),
            "Rename duplicates; LaTeX silently binds \\ref to the last definition.")
    missing_refs = [r for r in refs if r["key"] and r["key"] not in labels]
    if missing_refs:
        add("error", "undefined_ref",
            "%d \\ref target(s) have no \\label: %s." % (len(missing_refs),
              ", ".join("%s -> %s (%s)" % (r["cmd"], r["key"], r["at"]) for r in missing_refs[:8])),
            "Add \\label{key} after the caption/section, or fix the key spelling; then compile twice.")

    # ---- 3. citations --------------------------------------------------------
    bib_keys, bib_sources = set(), []
    for f in info["bib"]["files"]:
        bib_sources.append(f)
        bib_keys |= set(parse_bib_keys(root / f))
    if not bib_keys:  # unreferenced .bib lying next to the manuscript
        for cand in sorted(root.glob("*.bib")) + sorted(root.glob("**/*.bib")):
            if cand.is_file() and str(cand.relative_to(root)).replace("\\", "/") not in bib_sources:
                bib_keys |= set(parse_bib_keys(cand))
                bib_sources.append(str(cand.relative_to(root)))
    cites = {}
    for p, text in clean.items():
        for i, line in enumerate(text.split("\n"), 1):
            for m in re.finditer(r"\\(?:[cC]ite[a-zA-Z]*|nocite)\{([^}]+)\}", line):
                for k in m.group(1).split(","):
                    k = k.strip()
                    if k and k != "*":
                        cites.setdefault(k, _loc(root, p, i))
    if cites:
        if not bib_keys:
            add("error", "bib_missing",
                "%d citation key(s) used but no .bib could be read (%s)." % (len(cites), ", ".join(sorted(cites)[:8])),
                "Provide the .bib with real metadata, or write the entries; do not delete citations just to compile.")
        else:
            missing = {k: v for k, v in cites.items() if k not in bib_keys}
            if missing:
                add("error", "cite_missing_key",
                    "%d cited key(s) absent from the .bib: %s." % (len(missing),
                      ", ".join("%s (%s)" % (k, v) for k, v in list(missing.items())[:8])),
                    "Add the entry with verifiable metadata, or correct the key; check the .bib was actually loaded.")
            if not info["bib"]["bibliography"] and not info["bib"]["addbibresource"]:
                add("error", "bib_not_connected",
                    "Citations are used but no \\bibliography{...} / \\addbibresource{...} appears; nothing will print.",
                    "Add \\bibliographystyle{...} + \\bibliography{%s} before \\end{document} (or \\addbibresource for biblatex)."
                    % (",".join(Path(s).stem for s in bib_sources[:3]) or "refs"))
            unused = sorted(k for k in bib_keys if k not in cites)
            if unused:
                add("info", "bib_unused",
                    "%d .bib entries are never cited: %s." % (len(unused), ", ".join(unused[:8])),
                    "Expected when the .bib is a shared library; a bibliography prints only cited keys.")

    # ---- 4. assets -----------------------------------------------------------
    if info["graphics"]["missing"]:
        add("error", "missing_graphic",
            "Referenced but not found on disk: %s." % ", ".join(info["graphics"]["missing"][:8]),
            "Add the file, fix name/extension, or set \\graphicspath{{figures/}}.")
    if info["missing_includes"]:
        add("error", "missing_input",
            "\\input/\\include target missing: %s." % ", ".join(info["missing_includes"][:8]),
            "Create the subfile or correct the path (run from the main file's directory).")
    if info["bib"]["missing"]:
        add("error", "missing_bib",
            "\\bibliography points at missing file(s): %s." % ", ".join(info["bib"]["missing"]),
            "Create/copy the .bib or correct the name.")

    # ---- 5. encoding ---------------------------------------------------------
    for p in files:
        data = p.read_bytes()
        if data.startswith(b"\xef\xbb\xbf"):
            add("warn", "bom", "File starts with a UTF-8 BOM; some engines shift line 1.",
                "Re-save without BOM.", _loc(root, p, 1))
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as exc:
            line = data[: exc.start].count(b"\n") + 1
            add("error", "encoding", "Not valid UTF-8 at byte %d." % exc.start,
                "Re-save as UTF-8; if the real encoding is GBK, convert it explicitly.", _loc(root, p, line))
    has_cjk = bool(re.search(r"[\u4e00-\u9fff]", raw_all))
    if has_cjk and info["engine"] == "pdflatex":
        add("error", "cjk_engine", "CJK text present but the resolved engine is pdflatex.",
            "Compile with xelatex and \\usepackage[UTF8]{ctex} (or fontspec + \\setCJKmainfont).")

    # ---- 6. per-line source hygiene -----------------------------------------
    def masked(text):
        """Blank out things whose _ or # is legitimate, keeping line numbers intact."""
        keep_lines = lambda m: "\n" * m.group(0).count("\n") or " "
        text = re.sub(r"\\begin\{(?:equation|align|gather|multline|eqnarray|displaymath|math|split|aligned)\*?\}.*?"
                      r"\\end\{(?:equation|align|gather|multline|eqnarray|displaymath|math|split|aligned)\*?\}",
                      keep_lines, text, flags=re.S)
        text = re.sub(r"\\(?:cite[a-zA-Z]*|nocite|ref|eqref|autoref|cref|Cref|pageref|label|includegraphics|input|include|"
                      r"subfile|bibliography|bibliographystyle|addbibresource|usepackage|documentclass|url|href|"
                      r"graphicspath|setlength|addtolength|hspace|vspace|setcitestyle|SI|si|num|qty)\*?"
                      r"(?:\[[^\]]*\])?\{[^{}]*\}", keep_lines, text)
        return text

    for p, text in clean.items():
        scan_text = masked(text)
        for i, line in enumerate(scan_text.split("\n"), 1):
            stripped = line.strip()
            if not stripped or stripped.startswith("%"):
                continue
            probe = re.sub(r"\$[^$]*\$", " ", line)
            probe = re.sub(r"\\[a-zA-Z@]+\*?(\[[^\]]*\])?", " ", probe)
            if re.search(r"(?<!\\)[_#]", probe):
                add("warn", "unescaped_special",
                    "Unescaped _ or # in text mode: %s" % stripped[:90],
                    "Escape as \\_ \\# , or wrap in $...$ when it is a subscript/index.", _loc(root, p, i))
            if line.count("$") % 2 == 1:
                add("warn", "odd_dollar",
                    "Odd number of $ on this line: %s" % stripped[:90],
                    "Close the inline math; a lost $ turns the rest of the paragraph into math.", _loc(root, p, i))

    # ---- 7. tables and floats ------------------------------------------------
    for p, text in clean.items():
        for m in re.finditer(r"\\begin\{(table\*?|tablex)\}", text):
            start = m.start()
            line_no = text[:start].count("\n") + 1
            end = text.find("\\end{%s}" % m.group(1), start)
            body = text[start:end if end > 0 else start + 6000]
            for spec in re.finditer(r"\\begin\{(tabular\*?|tabularx|longtable|tabulary)\}(\{[^}]*\}|\[[^\]]*\]\{[^}]*\})", body):
                env, cols = spec.group(1), spec.group(2)
                ncols = sum(cols.count(c) for c in "clrpXS")
                controlled = re.search(r"\\resizebox|\\scalebox|\\small|\\footnotesize|\\scriptsize|tabularx|tabulary|\\setlength\{\\tabcolsep\}", body)
                if ncols >= 6 and not controlled:
                    add("warn", "wide_table",
                        "A %d-column %s has no width control; it will overflow into the margin." % (ncols, env),
                        "Prefer tabularx with X columns; or \\small + \\setlength{\\tabcolsep}{4pt}; \\resizebox is a last resort (it hides overflow instead of fixing layout).",
                        _loc(root, p, line_no))
            if re.search(r"\\resizebox\{\\textwidth\}|\{!?\s*\\textwidth\s*\}\s*\{!\}", body) or re.search(r"\\resizebox\{[^}]*\}\{!\}", body):
                add("warn", "scaled_table",
                    "Table is scaled with \\resizebox, so its font size no longer matches the body text.",
                    "Journal templates usually forbid this; restructure columns or use tabularx/\\small.", _loc(root, p, line_no))
            lab, cap = body.find("\\label"), body.find("\\caption")
            if lab != -1 and cap != -1 and lab < cap:
                add("error", "label_before_caption",
                    "\\label appears before \\caption inside this float, so \\ref prints the previous number.",
                    "Move \\label after \\caption.", _loc(root, p, line_no))
            if cap == -1:
                add("error", "float_without_caption",
                    "This table float has no \\caption; templates require one and it never enters the list of tables.",
                    "Add \\caption{...} before \\label.", _loc(root, p, line_no))
            if lab == -1:
                add("warn", "float_without_label",
                    "This table float has no \\label, so it cannot be cross-referenced.",
                    "Add \\label{tab:...} after the caption.", _loc(root, p, line_no))

        for m in re.finditer(r"\\begin\{(figure\*?)\}", text):
            start = m.start()
            line_no = text[:start].count("\n") + 1
            end = text.find("\\end{%s}" % m.group(1), start)
            body = text[start:end if end > 0 else start + 4000]
            if "\\caption" not in body:
                add("error", "float_without_caption", "This figure float has no \\caption.",
                    "Add \\caption{...} before \\label.", _loc(root, p, line_no))
            lab, cap = body.find("\\label"), body.find("\\caption")
            if lab != -1 and cap != -1 and lab < cap:
                add("error", "label_before_caption",
                    "\\label appears before \\caption inside this figure, so \\ref prints the previous number.",
                    "Move \\label after \\caption.", _loc(root, p, line_no))
            if lab == -1:
                add("warn", "float_without_label", "This figure float has no \\label.",
                    "Add \\label{fig:...} after the caption.", _loc(root, p, line_no))

    # floats never referenced from the text (journal style: every float must be cited)
    for key in [k for k in labels if k.startswith(("tab", "fig", "table", "figure"))]:
        if not any(r["key"] == key for r in refs):
            add("warn", "float_never_referenced",
                "\\label{%s} is never referenced in the text (%s)." % (key, ", ".join(labels[key][:2])),
                "Cite it as Table~\\ref{%s}; journals reject uncited floats." % key)

    # ---- 8. academic-writing hygiene ----------------------------------------
    for p, text in clean.items():
        for i, line in enumerate(text.split("\n"), 1):
            if re.search(r"\b(Figure|Fig\.|Table|Section|Eq\.|Equation)\s*\(?\d", line) and "\\ref" not in line:
                add("warn", "hardcoded_ref",
                    "Cross-reference written as literal text: %s" % line.strip()[:90],
                    "Use \\ref{}/\\eqref{} (with a non-breaking ~) so numbers survive reordering and template restyling.",
                    _loc(root, p, i))
            if re.search(r"(Figure|Table|Section|Equation)\s+\\ref", line):
                add("info", "nbsp_missing",
                    "Space before \\ref: %s" % line.strip()[:70],
                    "Use Figure~\\ref{...} so the number never starts a line alone.", _loc(root, p, i))
            if re.search(r"\\section\*?\{\s*\}", line):
                add("error", "empty_section", "Empty section heading.", "Fill or delete the heading.", _loc(root, p, i))

    loaded = {pk["name"] for pk in info["packages"]}
    for cmd, pkg in COMMAND_PACKAGES.items():
        if pkg.startswith("(") or "/" in pkg or " " in pkg:
            continue
        if pkg in loaded:
            continue
        for p, text in clean.items():
            for i, line in enumerate(text.split("\n"), 1):
                if re.search(r"\\%s(?![A-Za-z])" % re.escape(cmd), line):
                    add("error", "package_not_loaded",
                        "\\%s is used but \\usepackage{%s} is missing (compile will fail with 'Undefined control sequence')." % (cmd, pkg),
                        "Add \\usepackage{%s} to the preamble." % pkg, _loc(root, p, i))
                    break
            else:
                continue
            break

    # ---- 9. package / template conformance ----------------------------------
    if re.search(r"\\usepackage(\[[^\]]*\])?\{subfigure\}", clean_all):
        add("warn", "deprecated_subfigure", "subfigure is obsolete and clashes with caption/subcaption.",
            "Use subcaption (\\begin{subfigure}) and remove subfigure.")
    if re.search(r"\\usepackage(\[[^\]]*\])?\{(epsfig|psfig)\}", clean_all):
        add("warn", "deprecated_epsfig", "epsfig is obsolete.", "Use graphicx \\includegraphics.")
    hy = re.search(r"\\usepackage(\[[^\]]*\])?\{hyperref\}", clean_all)
    if hy:
        later = re.findall(r"\\usepackage(\[[^\]]*\])?\{([^}]+)\}", clean_all[hy.end():])
        later = [n for _, n in later if "cleveref" not in n]
        if later:
            add("warn", "hyperref_order",
                "hyperref is loaded before: %s." % ", ".join(later[:5]),
                "Load hyperref (nearly) last: after all packages, before cleveref.")
    if info["template_missing_fields"]:
        add("error", "template_field",
            "%s requires fields that are absent: %s." % (info["template_name"], ", ".join(info["template_missing_fields"])),
            "Fill every mandatory front-matter field; a journal class will typeset broken or blank metadata otherwise.")

    errors = [f for f in findings if f["level"] == "error"]
    return {
        "ok": not errors,
        "root": str(root),
        "main": info["main"],
        "engine": info["engine"],
        "template": info["template_name"],
        "counts": {"error": len(errors),
                   "warn": len([f for f in findings if f["level"] == "warn"]),
                   "info": len([f for f in findings if f["level"] == "info"])},
        "findings": findings,
        "stats": stats_all(root, info),
    }


# --------------------------------------------------------------------------- #
# Log triage
# --------------------------------------------------------------------------- #

WARN_PATTERNS = [
    ("overfull", r"Overfull \\hbox \(([\d.]+)pt too wide\)"),
    ("underfull", r"Underfull \\[hv]box"),
    ("missing_char", r"Missing character: There is no (.+?) in font"),
    ("font_shape", r"LaTeX Font Warning: Font shape `([^']+)' undefined"),
    ("hyperref_token", r"Token not allowed in a PDF string"),
    ("float_large", r"LaTeX Warning: (?:Float too large|`!?h' float specifier)"),
]


def parse_log(text, root):
    """Return (errors, warnings, summary)."""
    lines = text.replace("\r\n", "\n").split("\n")
    errors, warnings = [], {k: [] for k, _ in WARN_PATTERNS}
    warnings.update({"undefined_ref": [], "undefined_cite": [], "rerun": 0, "other": [],
                     "overfull_detail": []})

    err_re = re.compile(r"^(?P<file>[^\n]*?\.[A-Za-z0-9]+):(?P<line>\d+):\s*(?P<msg>.*)$")
    bang_re = re.compile(r"^!\s*(?P<msg>.*)$")
    not_error = re.compile(r"(Warning|Info|Overfull|Underfull|Missing character)", re.I)

    file_stack = []
    i = 0
    while i < len(lines):
        line = lines[i]
        message, file_ref, line_no = None, None, None

        m = err_re.match(line)
        if m and m.group("msg").strip() and not (not_error.search(m.group("msg")) and "Error" not in m.group("msg")):
            file_ref, line_no, message = m.group("file"), int(m.group("line")), m.group("msg").strip()
        else:
            mb = bang_re.match(line)
            if mb:
                message = mb.group("msg").strip()
                if file_stack:
                    file_ref = file_stack[-1]

        if message:
            detail = []
            j = i + 1
            while j < len(lines) and j < i + 8:
                nxt = lines[j]
                if err_re.match(nxt) or bang_re.match(nxt) or nxt.startswith("l."):
                    break
                if nxt.strip():
                    detail.append(nxt.strip())
                j += 1
            # l.NN and the offending source line
            src_line, src_no = None, None
            if j < len(lines) and lines[j].startswith("l."):
                mm = re.match(r"l\.(\d+)\s?(.*)", lines[j])
                if mm:
                    src_no, src_line = int(mm.group(1)), mm.group(2)
                    if line_no is None:
                        line_no = src_no
                if j + 1 < len(lines) and not lines[j + 1].startswith(("!", "l.")) and lines[j + 1].strip():
                    src_line = lines[j + 1].strip()
            # "Package X Error:" carries its text on the next line -- keep them together
            if message.rstrip().endswith("Error:") and detail:
                message = message.rstrip() + " " + detail[0]
            cls, cause, fix = classify(message + (" " + " ".join(detail) if detail else ""))
            error = {
                "id": "E%d" % (len(errors) + 1),
                "class": cls,
                "file": relpath(file_ref, root),
                "line": line_no,
                "message": message,
                "detail": " ".join(detail)[:400],
                "cause": cause,
                "fix": fix,
                "line_text": src_line or "",
            }
            errors.append(refine(error, root))
            i = j
            continue

        # --- warnings -------------------------------------------------------
        if re.search(r"LaTeX Warning: Reference `([^']+)' on page \d+ undefined", line):
            warnings["undefined_ref"].append(re.search(r"Reference `([^']+)'", line).group(1))
        elif re.search(r"(?:LaTeX|Package natbib|Package biblatex) Warning: Citation `([^']+)' .*undefined", line):
            warnings["undefined_cite"].append(re.search(r"Citation `([^']+)'", line).group(1))
        elif re.search(r"Rerun to get|Label\(s\) may have changed|Please \(re\)run", line):
            warnings["rerun"] += 1
        elif (om := re.search(r"Overfull \\hbox \(([\d.]+)pt too wide\)(.*?)(?:at lines? (\d+)(?:--(\d+))?)?$", line)):
            warnings["overfull"].append(line.strip()[:200])
            warnings.setdefault("overfull_detail", []).append({
                "pt": float(om.group(1)),
                "in_alignment": "alignment" in line,
                "in_paragraph": "paragraph" in line,
                "lines": [int(om.group(3)), int(om.group(4) or om.group(3))] if om.group(3) else None,
            })
        else:
            for key, pattern in WARN_PATTERNS:
                wm = re.search(pattern, line)
                if wm:
                    warnings[key].append(line.strip()[:200])
                    break
            else:
                if re.match(r"^! LaTeX Error|^! Package .* Error", line):
                    warnings["other"].append(line.strip()[:200])

        # crude file stack maintenance (only needed for unprefixed "! " errors)
        for tok in re.findall(r"\(([^()\s]+\.(?:tex|sty|cls|def|cfg|clo))", line):
            file_stack.append(tok)
        pops = line.count(")") - line.count("(")
        if pops > 0 and file_stack:
            file_stack = file_stack[: max(0, len(file_stack) - pops)]
        i += 1

    summary = {
        "errors": len(errors),
        "undefined_ref": sorted(set(warnings["undefined_ref"])),
        "undefined_cite": sorted(set(warnings["undefined_cite"])),
        "rerun_signals": warnings["rerun"],
        "overfull": len(warnings["overfull"]),
        "overfull_detail": warnings.get("overfull_detail", []),
        "underfull": len(warnings["underfull"]),
        "missing_char": sorted(set(warnings["missing_char"]))[:10],
        "font_shape": sorted(set(warnings["font_shape"]))[:10],
    }
    return errors, warnings, summary


def relpath(p, root):
    if not p:
        return None
    try:
        pp = Path(p)
        if pp.is_absolute():
            return str(pp.relative_to(Path(root)))
        return str(pp).lstrip("./")
    except (ValueError, OSError):
        return str(p)


def link_cascades(errors):
    """Mark errors that are probably consequences of an earlier one.

    TeX keeps going after an error, so one broken line can emit a cluster of
    messages. Reporting that cluster as N bugs is what makes naive agents fix
    the wrong thing; we point each symptom back at its cause instead.
    """
    SYMPTOM = re.compile(r"invalid in math mode|Extra \}, or forgotten|Emergency stop|"
                         r"Fatal error|Too many \}'s|Runaway argument|Paragraph ended", re.I)
    fatal_seen = None
    last_by_file = {}
    single_fix_class = {}  # classes whose repeats all trace back to one declaration
    for e in errors:
        f = e.get("file")
        prev = last_by_file.get(f)
        same_line = prev and e["line"] and prev["line"] and e["line"] == prev["line"]
        near_symptom = SYMPTOM.search(e["message"]) and prev and (
            e["line"] is None or prev["line"] is None or abs((e["line"] or 0) - (prev["line"] or 0)) <= 5)
        repeated_font = e["class"] in ("font_missing", "glyph_missing") and e["class"] in single_fix_class
        near_math = (e["class"] == "math_mode" and prev and prev["class"] == "math_mode" and e["line"] and prev["line"]
                     and 0 < e["line"] - prev["line"] <= 3)
        if near_math:
            e["cascade_of"] = prev.get("cascade_of", prev["id"])
            e["cause"] = "TeX is still inside the broken math started on the previous line; fix that one."
        elif repeated_font:
            e["cascade_of"] = single_fix_class[e["class"]]
            e["cause"] = "Same root as the first font error: one \\setCJKmainfont/\\setmainfont declaration fixes all of them."
        elif same_line or near_symptom:
            e["cascade_of"] = prev.get("cascade_of", prev["id"])
            e["cause"] = "Symptom of the earlier error on this line; fixing that one removes this."
        elif fatal_seen:
            e["cascade_of"] = fatal_seen
            e["cause"] = "Likely a cascade of %s (a missing file stops the run)." % fatal_seen
        else:
            e["likely_root"] = True
        if e["class"] in ("font_missing", "glyph_missing"):
            single_fix_class.setdefault(e["class"], e["id"])
        if e["class"] in ("missing_file", "capacity", "fatal"):
            fatal_seen = e["id"]
            e["likely_root"] = True
        last_by_file[f] = e
    return errors


def condense(errors):
    """Collapse repeats of the same class on the same line into one entry."""
    out, index = [], {}
    for e in errors:
        key = (e.get("file"), e.get("line"), e["class"])
        if key in index:
            keep = index[key]
            keep.setdefault("also_reported", 0)
            keep["also_reported"] += 1
            if e.get("cascade_of") and not keep.get("cascade_of"):
                keep["cascade_of"] = e["cascade_of"]
            continue
        index[key] = e
        out.append(e)
    return out


# --------------------------------------------------------------------------- #
# Build
# --------------------------------------------------------------------------- #

OVERFULL_TOLERANCE_PT = 5.0

RERUN_RE = re.compile(r"Rerun to get|Label\(s\) may have changed|undefined references|Please \(re\)run|rerunfilecheck.*changed", re.I)


def _pdf_pages_and_text(path):
    """Return (pages, text) using whichever PDF reader exists. (None, "") if none."""
    p = str(path)
    # 1. PyMuPDF (best coverage, ships with many scientific images)
    for mod in ("pymupdf", "fitz"):
        try:
            m = __import__(mod)
            doc = m.open(p)
            pages = doc.page_count
            chunks = [page.get_text() for page in doc]
            doc.close()
            return pages, "\n".join(chunks)
        except Exception:
            continue
    # 2. poppler CLI
    if which("pdfinfo"):
        rc, out, _ = run(["pdfinfo", p], timeout=60)
        m = re.search(r"Pages:\s+(\d+)", out)
        pages = int(m.group(1)) if m else None
        text = ""
        if which("pdftotext"):
            rc2, out2, _ = run(["pdftotext", "-q", p, "-"], timeout=60)
            if rc2 == 0:
                text = out2
        if pages:
            return pages, text
    elif which("pdftotext"):
        rc, out, _ = run(["pdftotext", "-q", p, "-"], timeout=60)
        if rc == 0:
            return None, out
    # 3. pypdf
    try:
        import pypdf
        reader = pypdf.PdfReader(p)
        pages = len(reader.pages)
        text = "\n".join((reader.pages[i].extract_text() or "") for i in range(pages))
        return pages, text
    except Exception:
        pass
    return None, ""


def pdf_info(path, keep_text=False):
    p = Path(path)
    if not p.exists():
        return None
    data = p.read_bytes()
    info = {"path": str(p), "bytes": len(data)}
    pages, text = _pdf_pages_and_text(p)
    if pages is None:
        # last resort: raw object scan (fails on object streams, so only a lower bound)
        pages = len(re.findall(rb"/Type\s*/Page[^s]", data))
        info["pages_source"] = "raw_scan_partial"
    else:
        info["pages_source"] = "reader"
    info["pages"] = pages
    info["pages_regex"] = pages  # kept for backward compatibility
    info["text_available"] = bool(text.strip())
    if text:
        info["text_chars"] = len(text)
        info["text_head"] = re.sub(r"\s+", " ", text)[:400]
    if keep_text:
        info["_text"] = text
    return info


def norm_words(s):
    return re.sub(r"\s+", " ", re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", " ", s.lower())).strip()


def content_coverage(root, info, pdf_text):
    """How much of the manuscript's prose actually reached the PDF.

    Catches silent damage that compiles cleanly: lost spaces from unescaped _,
    missing glyphs, text swallowed by an over-wide float or a broken \\input.
    """
    if not pdf_text:
        return {"available": False, "reason": "no PDF text extraction tool (pdftotext/PyMuPDF/pypdf)"}
    main = Path(info["main_abs"])
    files = [main] + [main.parent / inc for inc in info["includes"] if (main.parent / inc).exists()]
    prose = []
    for f in files:
        raw = strip_verbatim(strip_comments(read_text(f, 2000000)))
        raw = re.sub(r"\\(?:begin|end)\{[^}]*\}", " ", raw)
        raw = re.sub(r"\\[a-zA-Z@]+\*?(\[[^\]]*\])?(\{[^{}]*\})?", " ", raw)
        raw = re.sub(r"\$[^$]*\$", " ", raw)
        for sent in re.split(r"(?<=[.!?。！？])\s+|\n\s*\n", raw):
            words = [w for w in re.findall(r"[A-Za-z\u4e00-\u9fff]{2,}", sent)]
            if len(words) >= 6:
                prose.append(sent)
    prose = prose[:40]
    hay = norm_words(pdf_text)
    tokens = hay.split()
    pos = {}
    for i, w in enumerate(tokens):
        pos.setdefault(w, set()).add(i)

    def window_hit(words):
        """First and last word land within 7 tokens of each other (tolerates inserted math)."""
        starts = pos.get(words[0], set())
        ends = pos.get(words[-1], set())
        if not starts or not ends:
            return False
        for a in starts:
            for b in range(a, a + 8):
                if b in ends:
                    return True
        return False

    probes, hits = 0, 0
    missed = []
    for sent in prose:
        words = norm_words(sent).split()
        for k in range(0, max(1, len(words) - 4), 3):
            window = words[k:k + 5]
            if len(window) < 5:
                continue
            probes += 1
            if window_hit(window):
                hits += 1
            elif len(missed) < 5:
                missed.append(" ".join(window)[:60])
    # CJK text has no word boundaries: probe fixed 6-character windows instead
    hay_cjk = re.sub(r"\s+", "", pdf_text)
    cjk_probes = cjk_hits = 0
    for f in files:
        for run_ in re.findall(r"[\u4e00-\u9fff]{8,}", strip_comments(read_text(f, 2000000))):
            for k in range(0, len(run_) - 5, 6):
                cjk_probes += 1
                if run_[k:k + 6] in hay_cjk:
                    cjk_hits += 1
                elif len(missed) < 5:
                    missed.append(run_[k:k + 6])
    probes += cjk_probes
    hits += cjk_hits
    if not probes:
        return {"available": True, "sampled": 0, "note": "No extractable prose samples."}
    ratio = round(hits / probes, 3)
    out = {"available": True, "probes": probes, "matched": hits, "coverage": ratio,
           "cjk_probes": cjk_probes}
    if missed:
        out["missing_samples"] = missed
    if ratio < 0.9:
        out["warning"] = ("Only %d%% of 5-word windows were found in the PDF text. Content damage is likely: "
                          "lost spaces from an unescaped _, missing glyphs, text inside an over-wide float, "
                          "or a subfile that never got included." % round(ratio * 100))
    return out


def clean_aux(root, jobname):
    for ext in (".aux", ".log", ".out", ".toc", ".lof", ".lot", ".bbl", ".blg", ".fls", ".fdb_latexmk", ".synctex.gz"):
        for cand in [Path(root) / (jobname + ext)]:
            if cand.exists():
                try:
                    cand.unlink()
                except OSError:
                    pass


def build(root, engine="auto", max_passes=4, timeout=300, out_dir=None, clean=False, quiet=False):
    root = Path(root).resolve()
    info = scan(root)
    if not info.get("ok"):
        return info
    main = Path(info["main_abs"])
    workdir = main.parent
    jobname = main.stem

    auto = engine == "auto"
    if auto:
        engine = info["engine"]
    engine = engine.lower()
    if engine not in ENGINE_BINARIES:
        return {"ok": False, "error": "unknown_engine", "engine": engine}
    binary = which(ENGINE_BINARIES[engine])
    if not binary and auto and info["engine_confidence"] != "high":
        # last resort: any engine we can find
        for alt in ("xelatex", "lualatex", "pdflatex", "tectonic"):
            if which(alt):
                engine, binary = alt, which(alt)
                break
    if not binary:
        return {"ok": False, "error": "no_engine", "detail": "Required TeX engine unavailable: %s" % engine,
                "action": "Report the missing toolchain; do not fabricate a PDF."}

    if clean:
        clean_aux(workdir, jobname)

    flags = {
        "pdflatex": ["-interaction=nonstopmode", "-file-line-error", "-halt-on-error=false", "-no-shell-escape"],
        "xelatex": ["-interaction=nonstopmode", "-file-line-error", "-no-shell-escape"],
        "lualatex": ["-interaction=nonstopmode", "-file-line-error", "-no-shell-escape"],
        "latex": ["-interaction=nonstopmode", "-file-line-error"],
        "tectonic": ["-X", "compile", "--keep-logs", "--print"],
    }.get(engine, ["-interaction=nonstopmode", "-file-line-error"])
    flags = [f for f in flags if f != "-halt-on-error=false"]
    if engine != "tectonic":
        flags.append("-recorder")
    if max_passes < 1:
        return {"ok": False, "error": "max_passes must be positive"}
    pdf = workdir / (jobname + ".pdf")
    old_pdf = (pdf.stat().st_mtime_ns, pdf.stat().st_size) if pdf.is_file() else None

    passes, all_errors, log_text, timed_out = [], [], "", False
    bib_runs = []
    converged = False
    prev_aux_hash, stalled = None, False

    for n in range(1, max_passes + 1):
        if engine == "tectonic":
            cmd = [binary] + flags + [str(main)]
        else:
            cmd = [binary] + flags + [main.name]
        rc, out, secs = run(cmd, cwd=workdir, timeout=timeout, env=tex_env())
        log_path = workdir / (jobname + ".log")
        log_text = unwrap_log(read_text(log_path, 4000000) if log_path.exists() else out)
        errs, warns, summ = parse_log(log_text, workdir)
        produced = re.search(r"Output written on .*?\((\d+) pages?", log_text)
        passes.append({
            "pass": n, "cmd": " ".join(x if " " not in x else '"%s"' % x for x in cmd),
            "rc": rc, "seconds": round(secs, 1),
            "errors": summ["errors"], "undefined_ref": len(summ["undefined_ref"]),
            "undefined_cite": len(summ["undefined_cite"]),
            "pages": int(produced.group(1)) if produced else None,
            "timed_out": rc == 124,
        })
        all_errors = errs
        if rc == 124:
            timed_out = True
            break

        # bibliography step after the first pass
        if n == 1 and not errs:
            aux = workdir / (jobname + ".aux")
            aux_text = read_text(aux, 4000000) if aux.exists() else ""
            use_biber = info["bib"]["engine"] == "biber" or "\\abx@aux@cite" in aux_text
            use_bibtex = "\\citation{" in aux_text
            if use_biber or use_bibtex:
                tool = "biber" if use_biber else "bibtex"
                tb = which(tool)
                if tb:
                    # NB: bibtex rejects large max_print_line ("N is a bad max_print_line"), so run it with the plain environment
                    brc, bout, bsecs = run([tb, jobname], cwd=workdir, timeout=timeout)
                    bib_runs.append({"tool": tool, "rc": brc, "seconds": round(bsecs, 1),
                                     "output": bout.strip()[-800:]})
                else:
                    bib_runs.append({"tool": tool, "rc": 127,
                                     "error": "%s is not installed on PATH; citations cannot resolve" % tool})
                continue

        if not errs and summ["undefined_ref"] == [] and summ["undefined_cite"] == [] and summ["rerun_signals"] == 0 and n >= 2:
            converged = True
            break
        # stop burning passes when the .aux no longer changes
        if n >= 2 and not errs:
            import hashlib
            aux_path = workdir / (jobname + ".aux")
            h = hashlib.sha1(aux_path.read_bytes()).hexdigest() if aux_path.exists() else None
            if h and h == prev_aux_hash and summ["rerun_signals"] == 0:
                stalled = True
                break
            prev_aux_hash = h
        if errs:
            break

    current_pdf = (pdf.stat().st_mtime_ns, pdf.stat().st_size) if pdf.is_file() else None
    pdfmeta = pdf_info(pdf, keep_text=True) if current_pdf and current_pdf != old_pdf else None
    link_cascades(all_errors)
    all_errors = condense(all_errors)
    content = None
    if pdfmeta:
        text = pdfmeta.pop("_text", "")
        if text:
            content = content_coverage(root, info, text)

    # group by class for a fix batch
    groups = {}
    for e in all_errors:
        groups.setdefault(e["class"], []).append(e["id"])

    compiled = bool(pdfmeta and not all_errors and not timed_out and all(p["rc"] == 0 for p in passes)
                    and all(b["rc"] == 0 for b in bib_runs))
    ok = bool(compiled and converged and not summ["undefined_ref"] and not summ["undefined_cite"]
              and not summ["missing_char"])

    verdict = "clean" if ok else ("errors" if all_errors else "no_pdf" if not pdfmeta else "unstable")

    out = {
        "ok": ok,
        "verdict": verdict,
        "engine": engine,
        "root": str(root),
        "main": info["main"],
        "workdir": str(workdir),
        "jobname": jobname,
        "passes": passes,
        "bib": bib_runs,
        "converged": converged,
        "stalled": stalled,
        "pdf": pdfmeta,
        "error_count": len(all_errors),
        "errors": all_errors[:30],
        "error_groups": groups,
        "content_check": content,
        "warnings": {
            "undefined_ref": summ["undefined_ref"][:20],
            "undefined_cite": summ["undefined_cite"][:20],
            "overfull": summ["overfull"],
            "overfull_detail": sorted(summ.get("overfull_detail", []), key=lambda x: -x["pt"])[:8],
            "underfull": summ["underfull"],
            "missing_char": summ["missing_char"],
            "font_shape": summ["font_shape"],
        },
        "timed_out": timed_out,
        "log": str(workdir / (jobname + ".log")),
    }
    worst = (out["warnings"]["overfull_detail"] or [{}])[0]
    out["layout"] = {"max_overflow_pt": worst.get("pt", 0.0), "worst": worst or None,
                     "tolerance_pt": OVERFULL_TOLERANCE_PT, "ok": worst.get("pt", 0.0) <= OVERFULL_TOLERANCE_PT}
    if all_errors:
        roots = [e for e in all_errors if e.get("likely_root")]
        batch, seen = [], {}
        for e in roots:
            key = (e["class"], tuple(e.get("advice", [])))
            if key in seen:  # same defect elsewhere: one fix covers both
                seen[key]["also"] = seen[key].get("also", []) + ["%s:%s" % (e["file"], e["line"])]
                continue
            item = {"id": e["id"], "file": e["file"], "line": e["line"], "class": e["class"],
                    "fix": e["fix"], "advice": e.get("advice", [])}
            seen[key] = item
            batch.append(item)
        out["fix_batch"] = batch[:8]
        out["next"] = "Fix the %d root error(s) in fix_batch together, then rerun build. Errors with cascade_of are symptoms." % len(roots)
    elif not out["layout"]["ok"]:
        out["next"] = ("Compiles, but content overflows the text block by %.1fpt (lines %s). Fix the layout before delivery: "
                       "tabularx/X columns, shorter headers, \\small, or a sidewaystable; do not hide it with \\resizebox."
                       % (worst["pt"], worst.get("lines")))
    elif not pdfmeta:
        out["next"] = "No PDF produced and no parseable error. Read the tail of the .log; check %s.log exists." % jobname
    elif not ok:
        out["next"] = "PDF exists but errors remain; see errors[]."
    else:
        out["next"] = "Compiles clean. Verify content, then package outputs."

    # evidence artefacts
    ev = Path(out_dir) if out_dir else Path(root) / ".lex"
    ev.mkdir(parents=True, exist_ok=True)
    if log_text:
        (ev / "build.log").write_text(log_text, encoding="utf-8")
    prov = provenance(root, info, engine, passes, bib_runs, log_text, pdfmeta)
    (ev / "provenance.json").write_text(json.dumps(prov, ensure_ascii=False, indent=2), encoding="utf-8")
    (ev / "build_report.md").write_text(render_report(out, prov), encoding="utf-8")
    out["evidence_dir"] = str(ev)
    out["provenance"] = {k: prov[k] for k in ("engine", "dist_version", "command", "pass_count", "pdf_sha256") if k in prov}
    if pdfmeta:
        out["pdf"]["relative_path"] = pdf.relative_to(root).as_posix()
    out["source_hashes"] = local_sources(root, info)
    (ev / "build.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def local_sources(root, info):
    """Capture real project-local inputs plus bibliography inputs read outside TeX."""
    root = Path(root).resolve()
    main = Path(info["main_abs"])
    work = main.parent
    local = {main}
    ignored = {".aux", ".toc", ".out", ".log", ".fls", ".blg", ".bcf", ".lof", ".lot"}
    recorder = work / (main.stem + ".fls")
    for row in read_text(recorder).splitlines():
        if not row.startswith("INPUT "):
            continue
        path = (work / row[6:].strip().strip('"')).resolve()
        if root not in path.parents or not path.is_file() or path.suffix.lower() in ignored:
            continue
        if path == main.with_suffix(".pdf") or path.name.endswith(".run.xml"):
            continue
        local.add(path)
    for rel in info["files"] + info["bib"]["files"] + [g["path"] for g in info["graphics"]["found"]]:
        local.add((root / rel).resolve())
    for ext in ("*.bib", "*.bst", "*.cls", "*.sty", "*.bbx", "*.cbx", "*.lbx"):
        local.update(p for p in root.rglob(ext) if not set(p.relative_to(root).parts) & SKIP_DIRS)
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(local) if root in p.parents and p.is_file()}


def needs_biper_or(needs_biper, aux_text, needs_bibtex):
    if needs_biper:
        return True
    if needs_bibtex and re.search(r"\\citation\{", aux_text):
        return True
    return bool(re.search(r"\\abx@aux@cite", aux_text))


def provenance(root, info, engine, passes, bib_runs, log_text, pdfmeta):
    dist = None
    m = re.search(r"(TeX Live \d{4}|MiKTeX[^\n]*|tectonic [^\n]*)", log_text or "", re.I)
    if m:
        dist = m.group(1).strip()
    ver = None
    m = re.search(r"This is ([^,\n]+), Version ([^\s(]+)", log_text or "")
    if m:
        ver = {"format": m.group(1).strip(), "version": m.group(2).strip()}
    packages = sorted(set(re.findall(r"Package: (\S+) (\d{4}/\d{2}/\d{2}|v?[\d.]+)", log_text or "")))
    fonts = sorted(set(re.findall(r"Font Info:.*?font `([^']+)'", log_text or "")))[:20]
    sha = None
    if pdfmeta and Path(pdfmeta["path"]).exists():
        import hashlib
        sha = hashlib.sha256(Path(pdfmeta["path"]).read_bytes()).hexdigest()
    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "lex_version": VERSION,
        "engine": engine,
        "engine_version": ver,
        "dist_version": dist,
        "command": passes[0]["cmd"] if passes else None,
        "pass_count": len(passes),
        "pass_rciplog": [{"pass": p["pass"], "rc": p["rc"], "pages": p["pages"]} for p in passes],
        "bibtex": bib_runs,
        "packages": [{"name": n, "version": v} for n, v in packages][:60],
        "fonts": fonts,
        "pdf_sha256": sha,
        "main": info["main"],
        "source_files": info["files"][:60],
        "platform": sys.platform,
    }


def render_report(out, prov):
    L = []
    L.append("# Build report\n")
    L.append("- engine: `%s` (%s)" % (out["engine"], prov.get("dist_version") or "unknown distribution"))
    L.append("- command: `%s`" % (prov.get("command") or ""))
    L.append("- passes: %d, converged: %s" % (len(out["passes"]), out["converged"]))
    if out.get("pdf"):
        L.append("- output: `%s` (%s pages, %s bytes, sha256:%s)" % (
            Path(out["pdf"]["path"]).name, out["pdf"].get("pages_regex"), out["pdf"].get("bytes"), prov.get("pdf_sha256")))
    L.append("- verdict: **%s**\n" % out["verdict"])
    L.append("| pass | rc | errors | undefined ref | undefined cite | pages | seconds |")
    L.append("|---|---|---|---|---|---|---|")
    for p in out["passes"]:
        L.append("| %d | %d | %d | %d | %d | %s | %.1f |" % (
            p["pass"], p["rc"], p["errors"], p["undefined_ref"], p["undefined_cite"], p["pages"], p["seconds"]))
    if out["errors"]:
        L.append("\n## Errors\n")
        L.append("| id | class | file:line | message | fix |")
        L.append("|---|---|---|---|---|")
        for e in out["errors"]:
            L.append("| %s | %s | %s:%s | %s | %s |" % (
                e["id"], e["class"], e["file"] or "?", e["line"] or "?",
                e["message"].replace("|", "\\|")[:120], e["fix"].replace("|", "\\|")[:120]))
    w = out["warnings"]
    if w["overfull"] or w["undefined_ref"] or w["undefined_cite"] or w["missing_char"]:
        L.append("\n## Warnings\n")
        L.append("- overfull boxes: %d" % w["overfull"])
        L.append("- undefined refs: %s" % (", ".join(w["undefined_ref"]) or "none"))
        L.append("- undefined cites: %s" % (", ".join(w["undefined_cite"]) or "none"))
        L.append("- missing glyphs: %s" % (", ".join(w["missing_char"]) or "none"))
    return "\n".join(L) + "\n"


# --------------------------------------------------------------------------- #
# Case contract / result packaging
# --------------------------------------------------------------------------- #

def find_contract(obj, path=""):
    """Depth-first search for an output_contract-looking mapping."""
    if isinstance(obj, dict):
        for key in ("output_contract", "outputContract", "outputs", "deliverables"):
            if key in obj and isinstance(obj[key], (dict, list)):
                return obj[key], path + "/" + key
        for k, v in obj.items():
            if isinstance(v, (dict, list)):
                hit = find_contract(v, path + "/" + str(k))
                if hit:
                    return hit
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            hit = find_contract(v, "%s[%d]" % (path, i))
            if hit:
                return hit
    return None


def load_case(path):
    p = Path(path)
    if not p.exists():
        return None, "case file not found: %s" % path
    try:
        return json.loads(read_text(p)), None
    except json.JSONDecodeError as exc:
        return None, "case.json is not valid JSON: %s" % exc


def contract_fields(case):
    fields, where = [], None
    hit = find_contract(case)
    if hit:
        body, where = hit
        required = None
        if isinstance(body, dict) and isinstance(body.get("properties"), dict):
            required = body.get("required", [])
            body = {**dict.fromkeys(required, {}), **body["properties"]}
        elif isinstance(body, dict) and isinstance(body.get("required"), list):
            body = body["required"]
        elif isinstance(body, dict) and isinstance(body.get("fields"), list):
            body = body["fields"]
        if isinstance(body, dict):
            for k, v in body.items():
                fields.append({"name": k, "hint": v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)[:160],
                               "required": k in required if required is not None else True,
                               "type": v.get("type") if isinstance(v, dict) else None,
                               "schema": v if isinstance(v, dict) else {}})
        elif isinstance(body, list):
            for v in body:
                if isinstance(v, str):
                    fields.append({"name": v, "hint": ""})
                elif isinstance(v, dict):
                    name = v.get("name") or v.get("field") or v.get("id") or "?"
                    fields.append({"name": name, "hint": json.dumps(v, ensure_ascii=False)[:160],
                                   "required": v.get("required", True), "type": v.get("type")})
    case_id = case.get("case_id") or case.get("id") or (case.get("case") or {}).get("id") if isinstance(case.get("case"), dict) else case.get("case_id") or case.get("id")
    return {"case_id": case_id, "contract_path": where, "fields": fields}


RESULT_TEMPLATE = {
    "case_id": None,
    "status": "partial",
    "summary": "",
    "artifacts": {},
    "facts": [],
    "changes": [],
    "uncertainties": [],
    "verification": {},
    "provenance": {},
}


MAY_BE_EMPTY = ("uncertain", "limit", "open", "assumption", "risk", "todo", "question", "conflict")


def field_filled(name, value):
    """A contract field counts as filled unless it is null/blank -- or an empty list
    on a field where 'nothing open' is itself the answer (uncertainties and the like)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return False
    if isinstance(value, (list, dict)) and not value:
        return any(k in str(name).lower() for k in MAY_BE_EMPTY)
    return True


def valid_field(spec, obj):
    name = spec["name"]
    if name not in obj:
        return False
    value = obj[name]
    if value is None and not spec.get("required", True):
        return True
    typ = spec.get("type")
    types = {"array": list, "object": dict, "string": str, "integer": int,
             "number": (int, float), "boolean": bool, "null": type(None)}
    declared = typ if isinstance(typ, list) else [typ]
    if typ and not any(t in types and isinstance(value, types[t]) and
                       not (t in ("number", "integer") and isinstance(value, bool)) for t in declared):
        return False
    schema = spec.get("schema") or {}
    if isinstance(value, dict):
        if any(key not in value for key in schema.get("required", [])):
            return False
        if any(not valid_field({"name": k, "type": (v or {}).get("type"), "schema": v}, value)
               for k, v in schema.get("properties", {}).items() if k in value and isinstance(v, dict)):
            return False
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        item = schema["items"]
        if any(not valid_field({"name": "item", "type": item.get("type"), "schema": item}, {"item": v})
               for v in value):
            return False
    return field_filled(name, value)


def seed_result(case_path, root, patch_path=None, out_path=None):
    case, err = load_case(case_path)
    if err:
        return {"ok": False, "error": err}
    cf = contract_fields(case)
    result = json.loads(json.dumps(RESULT_TEMPLATE))
    result["case_id"] = cf["case_id"]
    patch = {}
    if patch_path and Path(patch_path).exists():
        try:
            patch = json.loads(read_text(patch_path))
        except json.JSONDecodeError as exc:
            return {"ok": False, "error": "patch is not valid JSON: %s" % exc}

    # every contract field must exist; unknown ones start as null so verify() can list them
    for f in cf["fields"]:
        name = f["name"]
        if name in patch:
            result[name] = patch[name]
        elif name not in result:
            result[name] = None
    for k, v in patch.items():
        result[k] = v
    result["case_id"] = cf["case_id"]

    if root:
        info = scan(root)
        if info.get("ok"):
            result["artifacts"].setdefault("main_tex", info["main"])
            result["artifacts"].setdefault("engine", info["engine"])
            result["artifacts"].setdefault("template", info["template_name"])
            bj = Path(root) / ".lex" / "build.json"
            if bj.exists():
                b = json.loads(read_text(bj))
                result["verification"]["compile"] = {
                    "verdict": b.get("verdict"), "engine": b.get("engine"),
                    "passes": len(b.get("passes", [])), "errors": b.get("error_count"),
                    "pdf_pages": (b.get("pdf") or {}).get("pages_regex"),
                }
                if b.get("pdf"):
                    result["artifacts"].setdefault("pdf", b["pdf"].get("relative_path") or Path(b["pdf"]["path"]).name)
            prv = Path(root) / ".lex" / "provenance.json"
            if prv.exists():
                result["provenance"] = json.loads(read_text(prv))
    dest = Path(out_path) if out_path else Path(root) / "result.json" if root else Path("result.json")
    dest.parent.mkdir(parents=True, exist_ok=True)
    delivery = dest.parent / "evidence" / "delivery.json"
    if delivery.is_file():
        summary = json.loads(read_text(delivery))
        result["artifacts"]["previews"] = summary.get("previews", [])
        if summary.get("preview_warning"):
            result.setdefault("uncertainties", []).append(summary["preview_warning"])
            if result["status"] in ("complete", "success"):
                result["status"] = "partial"
    missing = [f["name"] for f in cf["fields"] if not valid_field(f, result)]
    if missing and result["status"] in ("success", "complete"):
        result["status"] = "partial"
    result["contract_gaps"] = missing
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, dest)
    return {"ok": not missing, "result": str(dest), "case_id": result["case_id"],
            "contract_fields": [f["name"] for f in cf["fields"]],
            "empty_fields": missing,
            "next": "Fill empty_fields from real evidence, then run verify." if missing else "All contract fields populated."}


def preview_pdf(pdf, dest):
    try:
        import pymupdf
    except ImportError:
        try:
            import fitz as pymupdf
        except ImportError:
            if not which("pdftoppm"):
                return [], "No PyMuPDF or pdftoppm available for PNG previews"
            dest.mkdir(parents=True, exist_ok=True)
            rc, _, _ = run(["pdftoppm", "-png", "-r", "100", str(pdf), str(dest / "page")], timeout=90)
            return (sorted(dest.glob("page-*.png")), "") if rc == 0 else ([], "pdftoppm could not render the PDF")
    paths = []
    try:
        with pymupdf.open(pdf) as document:
            dest.mkdir(parents=True, exist_ok=True)
            for i, page in enumerate(document, 1):
                path = dest / f"page-{i:03}.png"
                page.get_pixmap(dpi=100, alpha=False).save(str(path))
                paths.append(path)
    except (OSError, RuntimeError, ValueError) as exc:
        return paths, str(exc)
    return paths, ""


def deliver(root, dest):
    """Copy the built project with its relative dependency tree and evidence."""
    src, dest = Path(root).resolve(), Path(dest).resolve()
    if src == dest or src in dest.parents or dest in src.parents:
        return {"ok": False, "error": "Use a separate delivery directory."}
    evidence = src / ".lex"
    report = evidence / "build.json"
    if not report.is_file():
        return {"ok": False, "error": "Build the project before collecting its artifacts."}
    build_info = json.loads(read_text(report))
    hashes = build_info.get("source_hashes") or {}
    paths = list(hashes)
    pdf = (build_info.get("pdf") or {}).get("relative_path")
    if pdf:
        paths.append(pdf)
        hashes = {**hashes, pdf: (build_info.get("provenance") or {}).get("pdf_sha256")}
    paths.extend(n for n in ("CHANGES.md", "SOURCES.md") if (src / n).is_file())
    if not paths:
        return {"ok": False, "error": "No editable files recorded. Rebuild the project."}
    for rel in paths:
        p = (src / rel).resolve()
        target = (dest / rel).resolve()
        if src not in p.parents or dest not in target.parents or not p.is_file():
            return {"ok": False, "error": "Missing or invalid build input", "file": rel}
        if rel in hashes and hashlib.sha256(p.read_bytes()).hexdigest() != hashes[rel]:
            return {"ok": False, "error": "Source or PDF changed since build; rebuild before delivery", "file": rel}
    for rel in paths:
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / rel, target)
    shutil.copytree(evidence, dest / "evidence", dirs_exist_ok=True)
    previews, warning = preview_pdf(dest / pdf, dest / "preview") if pdf else ([], "No compiled PDF")
    names = [p.relative_to(dest).as_posix() for p in previews]
    report = {"files": paths, "previews": names, "preview_warning": warning}
    (dest / "evidence" / "delivery.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return {"ok": True, **report, "destination": str(dest)}


def _recorded(uncertainties, pattern):
    """True when the unresolved item is openly listed in result.json.uncertainties."""
    if not uncertainties:
        return False
    return bool(re.search(pattern, json.dumps(uncertainties, ensure_ascii=False), re.I))


def verify(root, case_path=None):
    root = Path(root).resolve()
    checks = []
    rj = {}
    for cand in [root / "result.json"] + list(root.rglob("result.json"))[:1]:
        if cand.exists():
            try:
                rj = json.loads(read_text(cand))
            except json.JSONDecodeError:
                rj = {}
            break

    def add(name, ok, detail):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    info = scan(root)
    add("main_file", info.get("ok"), info.get("main") or info.get("error"))

    bj = next((c for c in (root / ".lex" / "build.json", root / "evidence" / "build.json") if c.exists()), None)
    build_info = json.loads(read_text(bj)) if bj else None
    add("build_evidence", bool(build_info), str(bj) if bj else "missing: run build first")
    if build_info:
        add("compiles_clean", build_info.get("ok"), "verdict=%s errors=%s" % (build_info.get("verdict"), build_info.get("error_count")))
        pdf = build_info.get("pdf") or {}
        rel_pdf = pdf.get("relative_path") or (Path(info["main"]).with_suffix(".pdf") if info.get("ok") else None)
        delivered = (root / rel_pdf).resolve() if rel_pdf else None
        exists = bool(delivered and root in delivered.parents and delivered.is_file())
        add("pdf_exists", exists, str(rel_pdf or "no PDF"))
        observed = pdf_info(delivered) if exists else None
        add("pdf_pages", bool(observed and (observed.get("pages") or 0) > 0), (observed or {}).get("pages"))
        expected = (build_info.get("provenance") or {}).get("pdf_sha256")
        digest = hashlib.sha256(delivered.read_bytes()).hexdigest() if exists else None
        add("evidence_matches_delivered_pdf", bool(expected and digest == expected), "built %s vs delivered %s" % (expected, digest))
        for gate, keyname in (("refs_resolved", "undefined_ref"), ("cites_resolved", "undefined_cite")):
            pending = build_info["warnings"][keyname]
            exempt = [k for k in pending if _recorded(rj.get("uncertainties"), re.escape(k))]
            add(gate, len(exempt) == len(pending), "all resolved" if not pending else "unresolved: %s%s" % (
                ", ".join(k for k in pending if k not in exempt) or "none",
                " (recorded as uncertainty: %s)" % ", ".join(exempt) if exempt else ""))
        worst = (build_info["warnings"].get("overfull_detail") or [{}])[0]
        over = worst.get("pt", 0.0) > OVERFULL_TOLERANCE_PT
        recorded = _recorded(rj.get("uncertainties"), r"overfull|overflow|溢出")
        add("no_overflow", (not over) or recorded, "max %.1fpt at lines %s%s" % (
            worst.get("pt", 0.0), worst.get("lines"), " (recorded as uncertainty)" if over and recorded else ""))
        add("converged", build_info.get("converged"),
            "passes=%d" % len(build_info.get("passes", [])))
        add("no_missing_glyph", not build_info["warnings"]["missing_char"], ", ".join(build_info["warnings"]["missing_char"][:5]) or "none")

    if build_info:
        hashes = build_info.get("source_hashes", {})
        if hashes:
            mismatches = []
            for rel, expected in hashes.items():
                p = (root / rel).resolve()
                if root not in p.parents or not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest() != expected:
                    mismatches.append(rel)
            add("sources_match_build", not mismatches, mismatches or "all recorded local inputs present and identical")
        else:
            add("sources_match_build", False, "Rebuild to record the editable source hashes.")
    # editable source delivered?
    tex_ok = info.get("ok") and (root / info["main"]).exists()
    add("editable_source", tex_ok, info.get("main") if info.get("ok") else "no main .tex")

    # change log / source map
    for name, label in (("CHANGES.md", "change_log"), ("SOURCES.md", "source_map")):
        hit = list(root.rglob(name))[:1]
        add(label, bool(hit), str(hit[0]) if hit else "missing: %s" % name)

    rj = None
    for cand in [root / "result.json"] + list(root.rglob("result.json"))[:1]:
        if cand.exists():
            rj = cand
            break
    add("result_json", bool(rj), str(rj) if rj else "missing")
    if rj and case_path and Path(case_path).exists():
        case, err = load_case(case_path)
        if not err:
            cf = contract_fields(case)
            res = json.loads(read_text(rj))
            empty = [f["name"] for f in cf["fields"] if not valid_field(f, res)]
            add("contract_complete", not empty, "empty: %s" % ", ".join(empty) if empty else "%d fields filled" % len(cf["fields"]))
            add("case_id_matches", str(res.get("case_id")) == str(cf["case_id"]), "%s vs %s" % (res.get("case_id"), cf["case_id"]))
    if rj:
        res = json.loads(read_text(rj))
        claimed = res.get("status")
        complete_ok = (all(c["ok"] for c in checks) and not res.get("uncertainties")
                       and (build_info or {}).get("verdict") == "clean")
        add("status_honest", claimed in ("partial", "failed") or (claimed in ("complete", "success") and complete_ok),
            "status=%s" % claimed)
        add("uncertainty_recorded", "uncertainties" in res, "uncertainties field present" if "uncertainties" in res else "missing")

    ok = all(c["ok"] for c in checks)
    failed = [c["check"] for c in checks if not c["ok"]]
    return {"ok": ok, "passed": len([c for c in checks if c["ok"]]), "total": len(checks),
            "failed": failed, "checks": checks,
            "next": "All gates pass; package outputs." if ok else "Close these gates: %s" % ", ".join(failed)}


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def main(argv=None):
    ap = argparse.ArgumentParser(prog="lex.py", description="LaTeX manuscript harness")
    ap.add_argument("--version", action="version", version="lex " + VERSION)
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("doctor", help="report available toolchain")

    p_scan = sub.add_parser("scan", help="inventory a project")
    p_scan.add_argument("root")

    p_audit = sub.add_parser("audit", help="static checks without compiling")
    p_audit.add_argument("root")

    p_build = sub.add_parser("build", help="multi-pass compile with triage")
    p_build.add_argument("root")
    p_build.add_argument("--engine", default="auto",
                         choices=["auto", "pdflatex", "xelatex", "lualatex", "latex", "tectonic"])
    p_build.add_argument("--max-passes", type=int, default=4)
    p_build.add_argument("--timeout", type=int, default=300)
    p_build.add_argument("--out", default=None, help="evidence directory (default ROOT/.lex)")
    p_build.add_argument("--clean", action="store_true", help="delete stale aux files first")

    p_pdf = sub.add_parser("pdf", help="page count and text of a PDF")
    p_pdf.add_argument("file")

    p_contract = sub.add_parser("contract", help="show output_contract fields")
    p_contract.add_argument("case")

    p_result = sub.add_parser("result", help="seed or patch result.json")
    p_result.add_argument("case")
    p_result.add_argument("root", nargs="?", default=None)
    p_result.add_argument("--patch", default=None)
    p_result.add_argument("--out", default=None)

    p_deliver = sub.add_parser("deliver", help="collect editable sources, local dependencies, PDF and build evidence")
    p_deliver.add_argument("root")
    p_deliver.add_argument("dest")

    p_verify = sub.add_parser("verify", help="acceptance gate")
    p_verify.add_argument("root")
    p_verify.add_argument("--case", default=None)

    args = ap.parse_args(argv)

    if args.cmd == "doctor":
        out = doctor()
    elif args.cmd == "scan":
        out = scan(args.root)
    elif args.cmd == "audit":
        out = audit(args.root)
    elif args.cmd == "build":
        out = build(args.root, engine=args.engine, max_passes=args.max_passes,
                    timeout=args.timeout, out_dir=args.out, clean=args.clean)
    elif args.cmd == "pdf":
        out = pdf_info(args.file) or {"ok": False, "error": "no such pdf: %s" % args.file}
    elif args.cmd == "contract":
        case, err = load_case(args.case)
        out = {"ok": False, "error": err} if err else contract_fields(case)
    elif args.cmd == "result":
        out = seed_result(args.case, args.root, args.patch, args.out)
    elif args.cmd == "deliver":
        out = deliver(args.root, args.dest)
    elif args.cmd == "verify":
        out = verify(args.root, args.case)
    else:
        ap.print_help()
        return 2

    json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0 if out.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())
