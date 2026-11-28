"""Input contract handling.

The evaluator hands us `/input/case.json` plus `/input/task.md`, but the exact
schema is case-specific.  Everything here is therefore *tolerant*: we never
assume a key exists, we never crash on an unexpected shape, and we record what
we could not resolve so the output can say so honestly.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import util
from .util import read_text

PATHY_RE = re.compile(
    r"(?:^|[\s\"'(\[])((?:\./|/|\.\./)?[\w\u4e00-\u9fff./\-]+\.(?:pdf|md|txt|csv|tsv|xlsx?|json|ya?ml|toml|ini|log|py|ipynb|tex|docx?|pptx?|png|jpg|jpeg|zip|sh))",
    re.I,
)

CONTRACT_HINT_KEYS = (
    "output_contract", "outputContract", "outputs", "expected_outputs",
    "deliverable_contract", "result_contract", "fields",
)

CASE_ID_KEYS = ("case_id", "caseId", "id", "task_id", "taskId", "slug")

LANG_HINTS = {
    "zh": ("中文", "汉语", "简体", "chinese"),
    "en": ("english", "英文", "英语"),
}


class Case:
    def __init__(self, case_id, root, raw, task_text="", materials=None,
                 contract=None, language=None, notes=None):
        self.case_id = case_id
        self.root = Path(root)
        self.raw = raw or {}
        self.task_text = task_text or ""
        self.materials = materials or []
        self.contract = contract or []
        self.language = language or "zh"
        self.notes = notes or []

    def to_dict(self):
        return dict(
            case_id=self.case_id,
            root=str(self.root),
            language=self.language,
            task_chars=len(self.task_text),
            materials=[str(m) for m in self.materials],
            contract=[c.get("name") for c in self.contract],
            notes=self.notes,
        )


def _walk_strings(obj, out, depth=0):
    if depth > 8:
        return
    if isinstance(obj, str):
        out.append(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            _walk_strings(v, out, depth + 1)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _walk_strings(v, out, depth + 1)


def _find_contract(raw):
    """Return a normalised list of {name, description, required} specs."""
    found = None
    for key in CONTRACT_HINT_KEYS:
        if isinstance(raw, dict) and key in raw:
            found = raw[key]
            break
    if found is None:
        for v in (raw.values() if isinstance(raw, dict) else []):
            if isinstance(v, dict):
                for key in CONTRACT_HINT_KEYS:
                    if key in v:
                        found = v[key]
                        break
            if found is not None:
                break
    if found is None:
        return []

    if isinstance(found, dict) and isinstance(found.get("properties"), dict):
        required = found.get("required", [])
        return [dict(name=k, description=v.get("description", "") if isinstance(v, dict) else "",
                     required=k in required, schema=v if isinstance(v, dict) else {})
                for k, v in found["properties"].items()]
    if isinstance(found, dict) and isinstance(found.get("fields"), list):
        found = found["fields"]
    specs = []
    if isinstance(found, dict):
        if all(isinstance(v, str) for v in found.values()) and "name" not in found:
            # mapping field -> description
            for k, v in found.items():
                specs.append(dict(name=k, description=v, required=True))
        elif "name" in found:
            specs.append(dict(name=found["name"],
                              description=found.get("description", ""),
                              required=found.get("required", True)))
        else:
            for k, v in found.items():
                desc = ""
                req = True
                if isinstance(v, dict):
                    desc = v.get("description") or v.get("desc") or ""
                    req = v.get("required", True)
                    nm = v.get("name", k)
                elif isinstance(v, str):
                    desc, nm = v, k
                else:
                    nm = k
                specs.append(dict(name=nm, description=desc, required=req,
                                  schema=v if isinstance(v, dict) else {}))
    elif isinstance(found, list):
        for item in found:
            if isinstance(item, str):
                specs.append(dict(name=item, description="", required=True))
            elif isinstance(item, dict):
                specs.append(dict(
                    name=item.get("name") or item.get("field") or item.get("key") or "field",
                    description=item.get("description") or item.get("desc") or "",
                    required=item.get("required", True), schema=item))
    return specs


def _find_case_id(raw, root):
    for k in CASE_ID_KEYS:
        if isinstance(raw, dict) and isinstance(raw.get(k), str) and raw[k].strip():
            return raw[k].strip()
    # fall back to directory name
    return Path(root).name or "case"


def _collect_materials(raw, root):
    seen, out = set(), []

    def add(p):
        p = Path(p)
        if not p.is_absolute():
            cand = (Path(root) / p)
            p = cand
        try:
            p = p.resolve()
        except Exception:
            return
        if p.exists() and p.is_file() and str(p) not in seen:
            seen.add(str(p))
            out.append(p)

    strings = []
    # Only material declarations are file references. The task and output
    # contract may name output files or examples and are not evidence.
    if isinstance(raw, dict):
        for k in ("materials", "files", "sources", "input", "inputs", "attachments", "resources"):
            if k in raw:
                _walk_strings(raw[k], strings)
    for s in strings:
        for m in PATHY_RE.finditer(s):
            add(m.group(1))
    # directory scan: everything under the case root, minus our own artefacts
    skip_dirs = {".cache", "cache", "output", "expected", "submission", "node_modules",
                 "__pycache__", ".git", ".mxw"}
    skip_names = {".mxw_state.json", ".ds_store"}
    if Path(root).exists():
        for p in sorted(Path(root).rglob("*")):
            if not p.is_file() or p.suffix.lower() not in util.TEXT_EXT | {".pdf", ".docx", ".xlsx"}:
                continue
            parts = {x.lower() for x in p.relative_to(root).parts}
            if parts & skip_dirs:
                continue
            if p.name.lower() in skip_names or p.name.startswith("."):
                continue
            add(p)
    return out


def _detect_language(task_text, raw):
    low = (task_text or "").lower()
    if any(h in low for h in LANG_HINTS["en"]):
        if not any(h in low for h in LANG_HINTS["zh"]):
            return "en"
    if any(h in low for h in LANG_HINTS["zh"]) and not any(h in low for h in LANG_HINTS["en"]):
        return "zh"
    if "language" in (raw or {}):
        v = str(raw["language"]).lower()
        if v.startswith("en"):
            return "en"
        if v.startswith("zh") or "chinese" in v:
            return "zh"
    lang = util.detect_lang(task_text) if task_text.strip() else "zh"
    return lang


def load_case(case_path, task_path=None, extra_dirs=None):
    notes = []
    case_path = Path(case_path) if case_path else None
    raw = {}
    root = case_path.parent if case_path else Path(task_path).parent if task_path else Path("/input")
    if case_path and case_path.exists():
        try:
            raw = json.loads(read_text(case_path))
        except Exception as exc:  # malformed json must not kill the run
            notes.append(f"case.json 解析失败（{exc}）；按空对象继续。")
            raw = {}
        if not isinstance(raw, dict):
            notes.append("case.json 根节点不是对象，按目录材料继续。")
            raw = {}
        root = case_path.parent
    else:
        notes.append("未找到 case.json；仅按 task.md 与材料目录工作。")

    task_text = ""
    for cand in [task_path, root / "task.md", root / "TASK.md"]:
        if cand and Path(cand).exists():
            task_text = read_text(cand)
            break
    if not task_text:
        # task may be embedded in the case payload
        for k in ("task", "instruction", "instructions", "prompt", "task_md"):
            if isinstance(raw.get(k), str) and len(raw[k]) > 40:
                task_text = raw[k]
                break
        if not task_text:
            notes.append("未找到 task.md，写作要求按默认规范执行。")

    materials = _collect_materials(raw, root)
    # The control envelope and the task describe the request; they are not
    # observations of an experiment. Embedded materials are reviewed by the agent.
    controls = {Path(x).resolve() for x in (case_path, task_path, root / "task.md") if x}
    materials = [p for p in materials if p.resolve() not in controls]
    for d in (extra_dirs or []):
        d = Path(d)
        if d.exists():
            for p in sorted(d.rglob("*")):
                if p.is_file() and p.suffix.lower() in util.TEXT_EXT | {".pdf"}:
                    if str(p) not in {str(x) for x in materials}:
                        materials.append(p)

    contract = _find_contract(raw)
    lang = _detect_language(task_text, raw)
    case = Case(_find_case_id(raw, root), root, raw, task_text,
                materials, contract, lang, notes)
    return case


# --------------------------------------------------------------------------
# writing brief parsed out of task.md
# --------------------------------------------------------------------------

SECTION_PATTERNS = [
    (r"方法(?:与|和)?(?:实验)?", "methods"),
    (r"method(?:s)?(?:\s+and\s+experiment\w*)?", "methods"),
    (r"材料与方法|materials?\s+and\s+methods?", "methods"),
    (r"实验(?:部分|章节)?", "methods"),
    (r"讨论|discussion", "discussion"),
    (r"结果|results?", "results"),
]


def parse_brief(task_text, lang="zh"):
    """Extract the writing constraints that actually change the deliverable."""
    t = task_text or ""
    low = t.lower()
    sec_match = re.search(r"(?:第\s*(\d+(?:\.\d+)*)\s*[章节]|(?:section|chapter)\s+(\d+(?:\.\d+)*))", t, re.I)
    brief = dict(
        section_number=next((v for v in sec_match.groups() if v), None) if sec_match else None,
        language=lang,
        section="methods",
        section_title="",
        word_limit=None,
        citation_style=None,
        target_venue=None,
        subsections=[],
        must_include=[],
        must_avoid=[],
        output_format="markdown",
    )

    for pat, sec in SECTION_PATTERNS:
        if re.search(pat, low, re.I):
            brief["section"] = sec
            break

    m = re.search(r"(\d{3,5})\s*(?:字|words?|词)", t, re.I)
    if m:
        brief["word_limit"] = int(m.group(1))

    for style in ("APA", "IEEE", "ACM", "GB/T 7714", "MLA", "Chicago",
                  "Nature", "Vancouver", "author-year", "numeric"):
        if style.lower() in low:
            brief["citation_style"] = style
            break

    m = re.search(r"(?:目标期刊|投稿|venue|journal)[：:\s]*([^\n，,。;；]{3,60})", t, re.I)
    if m:
        brief["target_venue"] = m.group(1).strip()

    for kw in ("LaTeX", "latex", "Markdown", "docx", "Word", "PDF"):
        if kw in t:
            brief["output_format"] = kw.lower()
            break

    # explicit subsection demands such as "需包含：数据集、基线、限制"
    m = re.search(r"(?:需包含|必须包含|包含以下|include)[：:\s]*([^\n。]{4,200})", t, re.I)
    if m:
        parts = re.split(r"[、,，;；/]| and ", m.group(1))
        brief["must_include"] = [p.strip() for p in parts if 2 <= len(p.strip()) <= 30]

    m = re.search(r"(?:不要|禁止|避免|do not|avoid)[：:\s]*([^\n。]{2,120})", t, re.I)
    if m:
        brief["must_avoid"] = [m.group(1).strip()]

    if brief["section"] == "methods":
        brief["section_title"] = ("方法与实验" if lang == "zh" else "Method and Experimental Setup")
    return brief
