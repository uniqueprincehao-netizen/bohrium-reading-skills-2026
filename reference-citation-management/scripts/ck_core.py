#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ck_core.py — reference library parsing, normalization and style rendering.

Pure standard library. No network, no third-party packages.

Canonical reference record (dict):
  key, src_ids, type, lang, authors[{family,given,full}], title, container,
  container_editors, year, volume, issue, pages, page_start, page_end,
  doi, url, publisher, place, edition, abstract, keywords, note, raw,
  merge, field_sources
"""

from __future__ import annotations

import json
import os
import re
import unicodedata

# --------------------------------------------------------------------------
# constants
# --------------------------------------------------------------------------

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")

STOP_EN = set("""a an the of and or for to in on at by with without from as into onto
is are was were be been being this that these those it its their our we they he she
not no nor but if then than so such can could may might will would shall should do
does did done have has had using use used based via per among between under over
study studies research paper article results result method methods approach data
analysis analyses new novel two three one also more most less least however thus
therefore whereas while both each other same different high low large small""".split())

STOP_ZH = set("""的 了 在 是 和 与 及 或 对 中 为 以 及 其 被 把 从 到 由 于 而 但 也
这 那 这些 那些 一个 一种 我们 他们 本文 本研究 该 此 可 可以 能够 具有 进行 通过
以及 并且 因此 所以 但是 然而 如果 因为 由于 根据 表明 显示 说明 指出 认为 提出
研究 结果 方法 数据 分析 问题 影响 作用 情况 方面 过程 关系 水平 程度 显著 提高
降低 增加 减少 主要 重要的 相关 上述 如下 其中 以上 以下 同时 目前 已经""".split())

TYPE_CODES = {  # GB/T 7714-2015 document type codes
    "journal": "J", "book": "M", "chapter": "M", "conference": "C",
    "thesis": "D", "report": "R", "standard": "S", "patent": "P",
    "newspaper": "N", "web": "EB/OL", "preprint": "EB/OL", "other": "Z",
}

TYPE_LABEL_EN = {
    "journal": "Journal Article", "book": "Book", "chapter": "Book Chapter",
    "conference": "Conference Paper", "thesis": "Thesis", "report": "Report",
    "standard": "Standard", "patent": "Patent", "newspaper": "Newspaper Article",
    "web": "Web Resource", "preprint": "Preprint", "other": "Other",
}

BIBTEX_OF_TYPE = {
    "journal": "article", "book": "book", "chapter": "incollection",
    "conference": "inproceedings", "thesis": "phdthesis", "report": "techreport",
    "standard": "misc", "patent": "misc", "newspaper": "article",
    "web": "online", "preprint": "unpublished", "other": "misc",
}

RIS_OF_TYPE = {
    "journal": "JOUR", "book": "BOOK", "chapter": "CHAP", "conference": "CONF",
    "thesis": "THES", "report": "RPRT", "standard": "STAND", "patent": "PAT",
    "newspaper": "NEWS", "web": "ELEC", "preprint": "UNPB", "other": "GEN",
}

ENW_OF_TYPE = {
    "journal": "Journal Article", "book": "Book", "chapter": "Book Section",
    "conference": "Conference Paper", "thesis": "Thesis", "report": "Report",
    "standard": "Standard", "patent": "Patent", "newspaper": "Newspaper Article",
    "web": "Web Page", "preprint": "Preprint", "other": "Generic",
}

# --------------------------------------------------------------------------
# small text helpers
# --------------------------------------------------------------------------


def nfkc(s):
    return unicodedata.normalize("NFKC", s or "")


def clean(s):
    """Collapse whitespace, strip control chars."""
    if s is None:
        return ""
    s = nfkc(str(s))
    s = s.replace("\u00a0", " ").replace("\u3000", " ")
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def cjk_ratio(s):
    s = s or ""
    letters = [c for c in s if not c.isspace()]
    if not letters:
        return 0.0
    return len(CJK_RE.findall(s)) / len(letters)


def detect_lang(s):
    return "zh" if cjk_ratio(s) >= 0.15 else "en"


def norm_title(s):
    """Aggressive title normalization used only for duplicate comparison."""
    s = nfkc(s or "").lower()
    s = re.sub(r"<[^>]+>", " ", s)                 # stray markup
    s = re.sub(r"[\[\]【】()（）{}<>《》「」“”\"'’,，。.;；:：!！?？\-–—_/\\|~·、]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def norm_doi(s):
    s = clean(s).lower()
    s = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*|https?://doi\.org/)", "", s)
    return s.strip().rstrip(".")


def strip_markup(s):
    s = re.sub(r"\$\$?[^$]*\$\$?", " ", s or "")
    s = re.sub(r"\\[a-zA-Z]+\*?(\[[^\]]*\])?(\{[^{}]*\})?", " ", s)
    s = re.sub(r"[*_`>#]", " ", s)
    return clean(s)


_TOKEN_CACHE = {}


def tokenize(s):
    """CJK character bigrams + latin word stems. Deterministic, order-stable."""
    if s in _TOKEN_CACHE:
        return _TOKEN_CACHE[s]
    s = nfkc(s or "").lower()
    toks = []
    for w in re.findall(r"[a-z][a-z0-9\-]{1,}", s):
        w = w.strip("-")
        if len(w) < 3 or w in STOP_EN:
            continue
        toks.append(w)
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", s):
        for i in range(len(run) - 1):
            bg = run[i:i + 2]
            if bg in STOP_ZH:
                continue
            toks.append(bg)
    out = tuple(toks)
    if len(_TOKEN_CACHE) < 20000:
        _TOKEN_CACHE[s] = out
    return out


def jaccard(a, b):
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def coverage(query, doc):
    """Fraction of query tokens present in doc tokens."""
    q = set(query)
    if not q:
        return 0.0
    return len(q & set(doc)) / len(q)


def idf_table(docs):
    import math
    df = {}
    for d in docs:
        for t in set(d):
            df[t] = df.get(t, 0) + 1
    n = max(1, len(docs))
    return {t: math.log((n + 1) / (c + 0.5)) for t, c in df.items()}


# --------------------------------------------------------------------------
# author handling
# --------------------------------------------------------------------------

_NAME_SPLIT = re.compile(r"\s*(?:;|；|,|，|、|\band\b|&|\|)\s*")


def parse_author_string(s):
    """Very tolerant author string splitter. Keeps 'Family, Given' pairs intact."""
    s = clean(s)
    if not s:
        return []
    # 'Zhang, San; Li, Si' -> protect family,given pairs
    if s.count(",") and re.search(r"[A-Za-z]", s):
        parts = [p.strip() for p in re.split(r";|；", s) if p.strip()]
        if len(parts) == 1:
            # "Zhang, San, Li, Si" is ambiguous; fall back to naive split
            parts = [p.strip() for p in re.split(r",\s*(?=[A-Z])", s) if p.strip()]
        return [p for p in parts if p]
    return [p for p in (x.strip() for x in _NAME_SPLIT.split(s)) if p]


def make_author(x):
    if isinstance(x, dict):
        fam = clean(x.get("family") or x.get("surname") or x.get("last") or x.get("姓") or "")
        giv = clean(x.get("given") or x.get("first") or x.get("名") or "")
        full = clean(x.get("name") or x.get("full") or x.get("literal") or "")
        if not full:
            if fam and giv:
                full = f"{fam}, {giv}" if not CJK_RE.search(fam) else f"{fam}{giv}"
            else:
                full = fam or giv
        if not fam and full:
            fam, giv = _split_full(full)
        return {"family": fam, "given": giv, "full": full or (fam + " " + giv).strip()}
    s = clean(x)
    if not s:
        return None
    fam, giv = _split_full(s)
    return {"family": fam, "given": giv, "full": s}


COMPOUND_SURNAMES = ("欧阳", "司马", "上官", "诸葛", "皇甫", "令狐", "慕容", "尉迟",
                     "长孙", "宇文", "司徒", "司空", "夏侯", "公孙", "端木", "东方",
                     "南宫", "独孤", "申屠", "太史", "轩辕", "钟离", "濮阳", "澹台")


def _is_initial(tok):
    t = tok.strip(".").strip()
    return bool(t) and len(t) <= 2 and (t.isupper() or len(t) == 1)


def _split_full(s):
    s = clean(s)
    if not s:
        return "", ""
    if CJK_RE.search(s):
        if len(s) <= 1:
            return s, ""
        for cs in COMPOUND_SURNAMES:
            if s.startswith(cs) and len(s) > len(cs):
                return cs, s[len(cs):]
        if len(s) <= 4:
            return s[0], s[1:]
        return s[:2], s[2:]
    if "," in s:
        fam, giv = s.split(",", 1)
        return clean(fam), clean(giv)
    toks = s.split()
    if len(toks) == 1:
        return toks[0], ""
    # trailing initials -> "Liu Y A" = family Liu, given Y A
    k = len(toks)
    while k > 1 and _is_initial(toks[k - 1]):
        k -= 1
    if 0 < k < len(toks):
        return " ".join(toks[:k]), " ".join(toks[k:])
    # leading initial -> "Y Liu" = family Liu
    if len(toks) == 2 and _is_initial(toks[0]):
        return toks[1], toks[0]
    return toks[-1], " ".join(toks[:-1])


def initials(given):
    if not given:
        return ""
    if CJK_RE.search(given):
        return given
    out = []
    for part in re.split(r"[\s\.\-]+", given):
        if part:
            out.append(part[0].upper() + ".")
    return " ".join(out)


def authors_list(ref):
    a = ref.get("authors") or []
    return [x for x in a if x.get("family") or x.get("full")]


def _cap(s):
    return s[:1].upper() + s[1:] if s else s


def fmt_authors_gb(ref, maxn=3):
    """GB/T 7714-2015: first 3 + ', 等' / ', et al.'; EN surname in CAPS."""
    au = authors_list(ref)
    lang = ref.get("lang", "en")
    if not au:
        return ""
    names = []
    for a in au[:maxn]:
        fam = a.get("family") or a.get("full")
        giv = a.get("given") or ""
        if CJK_RE.search(fam):
            names.append(fam + giv)
        elif lang == "zh" and CJK_RE.search(giv):
            names.append(fam + giv)
        else:
            fam_c = fam.upper()
            ini = initials(giv).replace(".", " ").replace("  ", " ").strip()
            names.append((fam_c + (" " + ini if ini else "")).strip())
    s = ", ".join(names)
    if len(au) > maxn:
        s += ", 等" if lang == "zh" else ", et al"
    return s


def fmt_authors_apa(ref, maxn=20):
    au = authors_list(ref)
    if not au:
        return ""
    lang = ref.get("lang", "en")
    names = []
    for a in au:
        fam = a.get("family") or a.get("full")
        giv = a.get("given") or ""
        if lang == "zh" or CJK_RE.search(fam):
            names.append(fam + giv)
        else:
            names.append(f"{fam}, {initials(giv)}".strip().rstrip(","))
    if len(names) == 1:
        return names[0]
    if len(names) <= maxn:
        return ", ".join(names[:-1]) + ", & " + names[-1]
    return ", ".join(names[:maxn - 1]) + ", . . . " + names[-1]


def fmt_authors_ieee(ref, maxn=6):
    au = authors_list(ref)
    if not au:
        return ""
    lang = ref.get("lang", "en")
    names = []
    for a in au[:maxn]:
        fam = a.get("family") or a.get("full")
        giv = a.get("given") or ""
        if lang == "zh" or CJK_RE.search(fam):
            names.append(fam + giv)
        else:
            names.append(f"{initials(giv)} {fam}".strip())
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return names[0] + " and " + names[1]
    s = ", ".join(names[:-1]) + ", and " + names[-1]
    if len(au) > maxn:
        s += ", et al."
    return s


def fmt_authors_mla(ref):
    au = authors_list(ref)
    if not au:
        return ""
    lang = ref.get("lang", "en")
    if lang == "zh":
        return "、".join((a.get("family") or "") + (a.get("given") or "") for a in au[:3])
    first = au[0]
    s = f"{first.get('family','')}, {first.get('given','')}".strip().rstrip(",")
    if len(au) == 1:
        return s
    if len(au) == 2:
        return s + ", and " + f"{au[1].get('given','')} {au[1].get('family','')}".strip()
    return s + ", et al."


def first_author_surname(ref):
    au = authors_list(ref)
    if not au:
        return ""
    return clean(au[0].get("family") or au[0].get("full") or "")


# --------------------------------------------------------------------------
# duplicate keys inside source records
# --------------------------------------------------------------------------

_FIELD_ALIASES = {
    "title": ["title", "题名", "篇名", "标题", "article_title", "primary_title", "name"],
    "container": ["container", "journal", "journal_title", "publication", "publication_title",
                  "container_title", "booktitle", "periodical", "source", "刊名", "期刊",
                  "来源", "报纸名", "丛书名"],
    "year": ["year", "date", "issued", "publication_year", "年", "年份", "出版年", "pub_year"],
    "volume": ["volume", "vol", "卷"],
    "issue": ["issue", "number", "num", "期", "期号"],
    "pages": ["pages", "page", "page_range", "页码", "起止页"],
    "doi": ["doi", "DOI", "DOI号"],
    "url": ["url", "link", "uri", "链接"],
    "publisher": ["publisher", "出版者", "出版社"],
    "place": ["place", "address", "publisher_address", "出版地"],
    "edition": ["edition", "版次", "版本"],
    "abstract": ["abstract", "summary", "摘要"],
    "keywords": ["keywords", "keyword", "关键词"],
    "authors": ["authors", "author", "作者", "creator", "creators", "作者姓名"],
    "type": ["type", "document_type", "item_type", "entry_type", "文献类型", "类型"],
    "lang": ["lang", "language", "语种", "语言"],
    "note": ["note", "备注", "notes", "extra"],
    "isbn": ["isbn", "ISSN", "issn"],
}


def _pick(d, names, default=""):
    for n in names:
        if n in d and d[n] not in (None, "", [], {}):
            return d[n]
    # case-insensitive pass
    low = {str(k).lower(): v for k, v in d.items()}
    for n in names:
        v = low.get(str(n).lower())
        if v not in (None, "", [], {}):
            return v
    return default


def _type_of(s):
    s = clean(s).lower()
    table = {
        "journal": "journal", "article": "journal", "j": "journal", "jour": "journal",
        "期刊": "journal", "期刊论文": "journal", "期刊文章": "journal",
        "book": "book", "monograph": "book", "m": "book", "专著": "book", "图书": "book",
        "chapter": "chapter", "incollection": "chapter", "book chapter": "chapter",
        "booksection": "chapter", "chapterinbook": "chapter", "析出文献": "chapter",
        "conference": "conference", "inproceedings": "conference", "proceedings": "conference",
        "conferencepaper": "conference", "c": "conference", "会议论文": "conference",
        "会议": "conference", "cpaper": "conference",
        "thesis": "thesis", "dissertation": "thesis", "phdthesis": "thesis",
        "mastersthesis": "thesis", "d": "thesis", "学位论文": "thesis",
        "report": "report", "techreport": "report", "r": "report", "报告": "report",
        "standard": "standard", "s": "standard", "标准": "standard",
        "patent": "patent", "p": "patent", "专利": "patent",
        "newspaper": "newspaper", "n": "newspaper", "报纸": "newspaper",
        "web": "web", "online": "web", "electronic": "web", "eb/ol": "web",
        "网页": "web", "网络资源": "web",
        "preprint": "preprint", "unpublished": "preprint", "arxiv": "preprint",
        "预印本": "preprint",
    }
    if s in table:
        return table[s]
    for k, v in table.items():
        if k and k in s:
            return v
    return "other"


def make_ref(raw, idx, source="library"):
    """Normalize any dict-ish record into the canonical schema."""
    if isinstance(raw, str):
        raw = {"title": raw}
    d = dict(raw or {})
    src_ids = []
    for k in ("key", "id", "ID", "citekey", "citation_key", "ref_id", "编号", "记录号"):
        if d.get(k) not in (None, ""):
            src_ids.append(str(d[k]))
    if not src_ids:
        src_ids.append(f"src{idx}")

    title = clean(_pick(d, _FIELD_ALIASES["title"]))
    title = re.sub(r"^\s*(?:\[[^\]]*\]|【[^】]*】)\s*", "", title)
    container = clean(_pick(d, _FIELD_ALIASES["container"]))

    year_raw = _pick(d, _FIELD_ALIASES["year"])
    year = None
    if isinstance(year_raw, (int, float)) and not isinstance(year_raw, bool):
        year = int(year_raw)
    else:
        m = re.search(r"(1[5-9]\d{2}|20\d{2}|21\d{2})", clean(str(year_raw)))
        if m:
            year = int(m.group(1))

    au_raw = _pick(d, _FIELD_ALIASES["authors"], [])
    if isinstance(au_raw, str):
        au_raw = parse_author_string(au_raw)
    if isinstance(au_raw, dict):
        au_raw = [au_raw]
    authors = []
    for a in (au_raw or []):
        if isinstance(a, dict) and "name" in a and not (a.get("family") or a.get("given")):
            for sub in parse_author_string(a["name"]):
                m = make_author(sub)
                if m:
                    authors.append(m)
            continue
        m = make_author(a)
        if m and (m["family"] or m["full"]):
            authors.append(m)

    pages = clean(str(_pick(d, _FIELD_ALIASES["pages"])))
    ps = pe = ""
    m = re.match(r"^\s*([A-Za-z]?\d+)\s*[-–—~至]\s*([A-Za-z]?\d+)\s*$", pages)
    if m:
        ps, pe = m.group(1), m.group(2)
    elif pages:
        ps = re.split(r"[-–—,，]", pages)[0].strip()

    kws = _pick(d, _FIELD_ALIASES["keywords"], [])
    if isinstance(kws, str):
        kws = [x.strip() for x in re.split(r"[;；,，、]", kws) if x.strip()]

    typ = _type_of(_pick(d, _FIELD_ALIASES["type"], ""))
    if typ == "other":
        if re.search(r"arxiv|biorxiv|medrxiv|ssrn|research square|预印本|preprint", container, re.I):
            typ = "preprint"
        elif re.search(r"proc\.|proceedings|conference|symposium|workshop|会议", container, re.I):
            typ = "conference"
        elif re.search(r"学刊|学报|杂志|journal|review|letters|transactions", container, re.I):
            typ = "journal"
        elif container and (str(_pick(d, _FIELD_ALIASES["volume"])).strip() or
                            pages or _pick(d, _FIELD_ALIASES["doi"])):
            # 有刊名且有卷/页/DOI，按期刊论文处理（最常见的缺省情形）
            typ = "journal"

    lang = clean(_pick(d, _FIELD_ALIASES["lang"], ""))[:2].lower()
    if lang not in ("zh", "en"):
        lang = detect_lang(title or container)

    ref = {
        "key": "", "src_ids": src_ids, "type": typ, "lang": lang,
        "authors": authors, "title": title, "container": container,
        "container_editors": [], "year": year,
        "volume": clean(str(_pick(d, _FIELD_ALIASES["volume"]))),
        "issue": clean(str(_pick(d, _FIELD_ALIASES["issue"]))),
        "pages": pages, "page_start": ps, "page_end": pe,
        "doi": norm_doi(_pick(d, _FIELD_ALIASES["doi"])),
        "url": clean(str(_pick(d, _FIELD_ALIASES["url"]))),
        "publisher": clean(str(_pick(d, _FIELD_ALIASES["publisher"]))),
        "place": clean(str(_pick(d, _FIELD_ALIASES["place"]))),
        "edition": clean(str(_pick(d, _FIELD_ALIASES["edition"]))),
        "abstract": clean(str(_pick(d, _FIELD_ALIASES["abstract"]))),
        "keywords": [clean(str(x)) for x in (kws or []) if clean(str(x))],
        "note": clean(str(_pick(d, _FIELD_ALIASES["note"]))),
        "raw": d, "merge": None,
        "field_sources": {}, "source_db": source,
    }
    for f in ("title", "container", "year", "volume", "issue", "pages", "doi",
              "publisher", "place", "authors", "abstract"):
        ref["field_sources"][f] = source
    return ref


# --------------------------------------------------------------------------
# BibTeX / RIS / EndNote parsers
# --------------------------------------------------------------------------

_BIB_TYPE_MAP = {
    "article": "journal", "inproceedings": "conference", "conference": "conference",
    "book": "book", "incollection": "chapter", "inbook": "chapter",
    "phdthesis": "thesis", "mastersthesis": "thesis", "thesis": "thesis",
    "techreport": "report", "report": "report", "misc": "other",
    "online": "web", "electronic": "web", "unpublished": "preprint",
    "booklet": "book", "manual": "report", "proceedings": "conference",
    "standard": "standard", "patent": "patent",
}


def parse_bibtex(text):
    out = []
    if not text:
        return out
    i, n = 0, len(text)
    while i < n:
        m = re.search(r"@(\w+)\s*\{", text[i:])
        if not m:
            break
        etype = m.group(1).lower()
        j = i + m.end()
        depth, start = 1, j
        while j < n and depth:
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
            j += 1
        body = text[start:j - 1]
        i = j
        if etype in ("comment", "string", "preamble"):
            continue
        km = re.match(r"\s*([^,\n]+)\s*,", body)
        key = clean(km.group(1)) if km else ""
        rest = body[km.end():] if km else body
        fields = {}
        pos = 0
        while pos < len(rest):
            fm = re.search(r"([A-Za-z][\w\-]*)\s*=\s*", rest[pos:])
            if not fm:
                break
            name = fm.group(1).lower()
            p = pos + fm.end()
            if p < len(rest) and rest[p] == "{":
                d, q = 1, p + 1
                while q < len(rest) and d:
                    if rest[q] == "{":
                        d += 1
                    elif rest[q] == "}":
                        d -= 1
                    q += 1
                val = rest[p + 1:q - 1]
                pos = q
            elif p < len(rest) and rest[p] == '"':
                q = rest.find('"', p + 1)
                q = len(rest) if q < 0 else q
                val = rest[p + 1:q]
                pos = q + 1
            else:
                vm = re.match(r"[^,\n]*", rest[p:])
                val = vm.group(0)
                pos = p + vm.end()
            fields[name] = re.sub(r"\s+", " ", val.replace("{", "").replace("}", "")).strip()
        d = {
            "id": key or fields.get("title", ""),
            "type": _BIB_TYPE_MAP.get(etype, "other"),
            "title": fields.get("title", ""),
            "authors": [a.strip() for a in re.split(r"\s+and\s+", fields.get("author", "")) if a.strip()],
            "year": fields.get("year") or fields.get("date", ""),
            "container": fields.get("journal") or fields.get("journaltitle")
                         or fields.get("booktitle") or "",
            "volume": fields.get("volume", ""), "issue": fields.get("number", ""),
            "pages": fields.get("pages", "").replace("--", "-").replace("–", "-"),
            "doi": fields.get("doi", ""), "url": fields.get("url", ""),
            "publisher": fields.get("publisher", ""), "place": fields.get("address", ""),
            "abstract": fields.get("abstract", ""),
            "keywords": fields.get("keywords", ""),
            "note": fields.get("note", ""),
        }
        if fields.get("eprint") and "arxiv" in (fields.get("archiveprefix", "").lower() or "arxiv"):
            d["container"] = d["container"] or "arXiv"
            d["type"] = "preprint"
        out.append(d)
    return out


def parse_ris(text):
    recs, cur, last = [], {}, None
    for line in (text or "").splitlines():
        m = re.match(r"^([A-Z][A-Z0-9])\s{1,2}-\s?(.*)$", line)
        if not m:
            if cur and last and line.strip():
                cur[last] = (cur.get(last, "") + " " + line.strip()).strip()
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "TY":
            cur, last = {"type": _ris_type(val)}, "type"
            continue
        if tag == "ER":
            if cur:
                recs.append(_ris_to_dict(cur))
            cur, last = {}, None
            continue
        if not cur:
            continue
        keymap = {"TI": "title", "T1": "title", "JO": "container", "JF": "container",
                  "T2": "container", "JA": "container", "PY": "year", "Y1": "year",
                  "VL": "volume", "IS": "issue", "SP": "page_start", "EP": "page_end",
                  "DO": "doi", "UR": "url", "PB": "publisher", "CY": "place",
                  "AB": "abstract", "KW": "keywords", "ID": "id", "N1": "note",
                  "SN": "isbn"}
        if tag == "AU" or tag == "A1":
            cur.setdefault("authors", []).append(val)
        elif tag in keymap:
            k = keymap[tag]
            if k == "keywords":
                cur.setdefault("keywords", []).append(val)
            elif k == "page_start" and "page_start" in cur:
                cur["page_end"] = val
            elif k not in cur or not cur[k]:
                cur[k] = val
        last = tag
    if cur:
        recs.append(_ris_to_dict(cur))
    return recs


def _ris_type(v):
    v = (v or "").upper()
    m = {"JOUR": "journal", "JFULL": "journal", "MGZN": "journal", "BOOK": "book",
         "CHAP": "chapter", "CONF": "conference", "CPAPER": "conference",
         "THES": "thesis", "RPRT": "report", "STAND": "standard", "PAT": "patent",
         "NEWS": "newspaper", "ELEC": "web", "UNPB": "preprint", "GEN": "other"}
    return m.get(v, "other")


def _ris_to_dict(cur):
    d = dict(cur)
    if d.get("page_start") and d.get("page_end"):
        d["pages"] = f"{d['page_start']}-{d['page_end']}"
    return d


def parse_enw(text):
    recs, cur = [], {}
    for line in (text or "").splitlines():
        if not line.strip():
            if cur:
                recs.append(cur)
                cur = {}
            continue
        m = re.match(r"^%(\w)\s(.*)$", line)
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        keymap = {"T": "title", "J": "container", "B": "container", "D": "year",
                  "V": "volume", "N": "issue", "P": "pages", "R": "doi", "U": "url",
                  "I": "publisher", "C": "place", "X": "abstract", "0": "type",
                  "K": "keywords", "Z": "note", "@": "isbn", "F": "id"}
        if tag == "A":
            cur.setdefault("authors", []).append(val)
        elif tag in keymap:
            k = keymap[tag]
            if k == "type":
                cur["type"] = _enw_type(val)
            elif k not in cur or not cur[k]:
                cur[k] = val
    if cur:
        recs.append(cur)
    return recs


def _enw_type(v):
    v = (v or "").lower()
    if "journal" in v:
        return "journal"
    if "book section" in v or "chapter" in v:
        return "chapter"
    if "book" in v:
        return "book"
    if "conference" in v:
        return "conference"
    if "thesis" in v:
        return "thesis"
    if "report" in v:
        return "report"
    if "web" in v:
        return "web"
    if "preprint" in v:
        return "preprint"
    if "patent" in v:
        return "patent"
    if "standard" in v:
        return "standard"
    if "newspaper" in v or "magazine" in v:
        return "newspaper"
    return "other"


# --------------------------------------------------------------------------
# library loading
# --------------------------------------------------------------------------

def load_library(obj, base_dir=""):
    """Accept: list[dict] | dict{items/records/references} | bib/ris/enw text | path."""
    if obj is None:
        return [], {"source": "none", "count": 0}
    if isinstance(obj, str):
        s = obj.strip()
        p = s if os.path.isabs(s) else os.path.join(base_dir, s)
        if len(s) < 500 and os.path.isfile(p):
            with open(p, "r", encoding="utf-8-sig", errors="replace") as f:
                return load_library(f.read(), base_dir)
        if s.startswith("[") or s.startswith("{"):
            try:
                return load_library(json.loads(s), base_dir)
            except Exception:
                pass
        if re.search(r"@\w+\s*\{", s):
            recs = parse_bibtex(s)
            return _finish_lib(recs, "bibtex"), {"source": "bibtex-text", "count": len(recs)}
        if re.search(r"^TY\s{1,2}-", s, re.M):
            recs = parse_ris(s)
            return _finish_lib(recs, "ris"), {"source": "ris-text", "count": len(recs)}
        if re.search(r"^%0\s", s, re.M):
            recs = parse_enw(s)
            return _finish_lib(recs, "endnote"), {"source": "endnote-text", "count": len(recs)}
        return [], {"source": "unparsed-string", "count": 0}

    if isinstance(obj, dict):
        for k in ("items", "records", "references", "refs", "bibliography",
                  "entries", "library", "文献", "文献库", "data"):
            if isinstance(obj.get(k), (list, dict, str)):
                lib, meta = load_library(obj[k], base_dir)
                if lib:
                    return lib, meta
        if obj.get("title") or obj.get("题名"):
            return _finish_lib([obj], "library"), {"source": "single-record", "count": 1}
        return [], {"source": "empty-dict", "count": 0}

    if isinstance(obj, list):
        recs = []
        for x in obj:
            if isinstance(x, str):
                recs.extend(load_library(x, base_dir)[0] or [])
            elif isinstance(x, dict):
                recs.append(x)
        return _finish_lib(recs, "library"), {"source": "list", "count": len(recs)}
    return [], {"source": "unknown", "count": 0}


def _finish_lib(raws, source):
    lib = []
    for i, r in enumerate(raws):
        try:
            ref = make_ref(r, i, source)
        except Exception:
            continue
        if not (ref["title"] or ref["doi"]):
            continue
        ref["key"] = f"R{len(lib) + 1:04d}"
        lib.append(ref)
    return lib


# --------------------------------------------------------------------------
# rendering: GB/T 7714-2015 / APA 7 / IEEE / MLA 9 / Chicago
# --------------------------------------------------------------------------

def _pages_gb(ref):
    if ref.get("page_start") and ref.get("page_end"):
        return f"{ref['page_start']}-{ref['page_end']}"
    return ref.get("pages") or ""


def _dot(s):
    s = clean(s)
    if not s:
        return ""
    return s if s[-1] in ".!?。！？" else s + "."


def fmt_gb7714(ref, number=None):
    """GB/T 7714-2015 顺序编码制 entry (without the leading [n])."""
    t = ref.get("type", "other")
    code = TYPE_CODES.get(t, "Z")
    au = fmt_authors_gb(ref)
    title = clean(ref.get("title"))
    cont = clean(ref.get("container"))
    yr = ref.get("year") or ""
    vol, iss, pg = ref.get("volume", ""), ref.get("issue", ""), _pages_gb(ref)
    pub, place = clean(ref.get("publisher")), clean(ref.get("place"))
    head = ((au + ". ") if au else "") + f"{title}[{code}]."

    def loc_year(with_pages=True):
        loc = place + (": " + pub if pub else "") if (place or pub) else ""
        tail = ", ".join(x for x in [loc, str(yr)] if x)
        if with_pages and pg:
            tail += f": {pg}"
        return tail

    if t in ("journal", "newspaper"):
        tail = cont
        if yr:
            tail += (", " if tail else "") + str(yr)
        if vol:
            tail += f", {vol}"
        if iss:
            tail += f"({iss})"
        if pg:
            tail += f": {pg}"
        body = head + (" " + tail + "." if tail else "")
    elif t in ("book", "report", "standard"):
        body = head
        if ref.get("edition"):
            body += (f" {ref['edition']}版." if ref.get("lang") == "zh"
                     else f" {ref['edition']} ed.")
        tail = loc_year(with_pages=(t == "book"))
        body += (" " + tail + ".") if tail else ""
    elif t in ("chapter", "conference"):
        eds = ref.get("container_editors") or []
        ed = ", ".join(e.get("full", "") for e in eds) + ". " if eds else ""
        body = head[:-1] + "//" + ed + cont + "."
        tail = loc_year()
        body += (" " + tail + ".") if tail else ""
    elif t == "thesis":
        body = head
        tail = ", ".join(x for x in [place + (": " + pub if pub else ""), str(yr)] if x)
        body += (" " + tail + ".") if tail else ""
    elif t == "patent":
        ident = ref.get("note") or (ref.get("raw", {}) or {}).get("patent_number", "")
        body = ((au + ". ") if au else "") + title + (f": {ident}" if ident else "") + f"[{code}]."
        if yr:
            body += f" {yr}."
    elif t in ("web", "preprint"):
        body = head
        if cont:
            body += " " + cont + "."
        if yr:
            body += f" ({yr})."
        url = ref.get("url") or (f"https://doi.org/{ref['doi']}" if ref.get("doi") else "")
        if url:
            body += " " + url + "."
    else:
        body = head
        tail = ", ".join(x for x in [cont, place, pub, str(yr)] if x)
        body += (" " + tail + ".") if tail else ""

    s = re.sub(r"\s+", " ", body)
    s = s.replace(" .", ".").replace("..", ".").replace(",.", ",")
    s = s.strip()
    if ref.get("doi") and t not in ("web", "preprint"):
        s += f" DOI: {ref['doi']}."
    if number is not None:
        s = f"[{number}] {s}"
    return s


def fmt_apa(ref, number=None):
    t = ref.get("type", "other")
    au = fmt_authors_apa(ref)
    yr = ref.get("year")
    y = f"({yr})." if yr else "(n.d.)."
    title = clean(ref.get("title"))
    cont = clean(ref.get("container"))
    vol, iss, pg = ref.get("volume", ""), ref.get("issue", ""), _pages_gb(ref).replace("-", "–")
    pub, place = clean(ref.get("publisher")), clean(ref.get("place"))

    if t in ("journal", "newspaper"):
        src = cont
        if vol:
            src += f", {vol}"
        if iss:
            src += f"({iss})"
        if pg:
            src += f", {pg}"
        s = f"{au} {y} {title}. {src}."
    elif t == "chapter":
        eds = ref.get("container_editors") or []
        ed = ", ".join(f"{e.get('given','')} {e.get('family','')}".strip() for e in eds)
        ed_s = f"In {ed} (Ed.), " if ed else "In "
        s = f"{au} {y} {title}. {ed_s}{cont}"
        s += f" (pp. {pg})" if pg else ""
        s += f". {pub}."
    elif t in ("book", "report", "standard"):
        ed = ""
        if ref.get("edition"):
            ed = f" ({ref['edition']} ed.)" if ref.get("lang") == "en" else f"（第{ref['edition']}版）"
        s = f"{au} {y} {title}{ed}. {pub}."
    elif t == "conference":
        s = f"{au} {y} {title}. In {cont}"
        s += f" (pp. {pg})" if pg else ""
        s += f". {pub}."
    elif t == "thesis":
        s = f"{au} {y} {title} [Doctoral dissertation]. {pub}."
    elif t in ("web", "preprint"):
        url = ref.get("url") or (f"https://doi.org/{ref['doi']}" if ref.get("doi") else "")
        s = f"{au} {y} {title}. {cont}".strip() + (f". {url}" if url else "")
    else:
        s = f"{au} {y} {title}. {cont}."
    if ref.get("doi"):
        s += f" https://doi.org/{ref['doi']}"
    s = re.sub(r"\s+", " ", s).replace(" .", ".").strip()
    return (f"{number}. " if number is not None else "") + s


def fmt_ieee(ref, number=None):
    t = ref.get("type", "other")
    au = fmt_authors_ieee(ref)
    title = clean(ref.get("title"))
    cont = clean(ref.get("container"))
    vol, iss, pg = ref.get("volume", ""), ref.get("issue", ""), _pages_gb(ref).replace("-", "–")
    yr = ref.get("year") or ""
    if t in ("journal", "newspaper"):
        s = f'{au}, "{title}," {cont}'
        if vol:
            s += f", vol. {vol}"
        if iss:
            s += f", no. {iss}"
        if pg:
            s += f", pp. {pg}"
        s += f", {yr}"
    elif t == "conference":
        s = f'{au}, "{title}," in {cont}'
        if pg:
            s += f", pp. {pg}"
        s += f", {yr}"
    elif t in ("book", "report", "standard"):
        s = f'{au}, {title}. {clean(ref.get("place"))}: {clean(ref.get("publisher"))}, {yr}'
    elif t == "chapter":
        s = f'{au}, "{title}," in {cont}. {clean(ref.get("place"))}: {clean(ref.get("publisher"))}, {yr}'
        if pg:
            s += f", pp. {pg}"
    elif t == "thesis":
        s = f'{au}, "{title}," {ref.get("note") or "Ph.D. dissertation"}, {clean(ref.get("publisher"))}, {yr}'
    else:
        s = f'{au}, "{title}," {cont}, {yr}'
    if ref.get("doi"):
        s += f", doi: {ref['doi']}"
    s = re.sub(r"\s+", " ", s).replace(" ,", ",").strip()
    if not s.endswith("."):
        s += "."
    return (f"[{number}] " if number is not None else "") + s


def fmt_mla(ref, number=None):
    au = fmt_authors_mla(ref)
    title = clean(ref.get("title"))
    cont = clean(ref.get("container"))
    vol, iss, pg = ref.get("volume", ""), ref.get("issue", ""), _pages_gb(ref)
    yr = ref.get("year") or ""
    q = lambda x: x if CJK_RE.search(x or "") else f'"{x}"'
    s = f"{au}. {q(title)}. {cont}"
    if vol:
        s += f", vol. {vol}"
    if iss:
        s += f", no. {iss}"
    s += f", {yr}"
    if pg:
        s += f", pp. {pg}"
    s += "."
    if ref.get("doi"):
        s += f" https://doi.org/{ref['doi']}."
    s = re.sub(r"\s+", " ", s).strip()
    return (f"{number}. " if number is not None else "") + s


def fmt_chicago(ref, number=None):
    au = fmt_authors_apa(ref).replace(", & ", ", and ")
    title = clean(ref.get("title"))
    cont = clean(ref.get("container"))
    vol, iss, pg = ref.get("volume", ""), ref.get("issue", ""), _pages_gb(ref).replace("-", "–")
    yr = ref.get("year") or "n.d."
    s = f'{au}. {yr}. "{title}." {cont}'
    if vol:
        s += f" {vol}"
    if iss:
        s += f" ({iss})"
    if pg:
        s += f": {pg}"
    s += "."
    if ref.get("doi"):
        s += f" https://doi.org/{ref['doi']}."
    return (f"{number}. " if number is not None else "") + re.sub(r"\s+", " ", s).strip()


STYLES = {
    "gb7714": {"fn": fmt_gb7714, "label": "GB/T 7714-2015 顺序编码制", "intext": "numeric"},
    "apa": {"fn": fmt_apa, "label": "APA 7th", "intext": "author-year"},
    "ieee": {"fn": fmt_ieee, "label": "IEEE", "intext": "numeric"},
    "mla": {"fn": fmt_mla, "label": "MLA 9th", "intext": "author-page"},
    "chicago": {"fn": fmt_chicago, "label": "Chicago author-date", "intext": "author-year"},
}

_STYLE_ALIASES = {
    "gb7714": "gb7714", "gb": "gb7714", "gbt7714": "gb7714", "gbt": "gb7714",
    "gb/t7714": "gb7714", "gb/t 7714-2015": "gb7714", "gb7714-2015": "gb7714",
    "国标": "gb7714", "中国国标": "gb7714", "顺序编码制": "gb7714",
    "apa": "apa", "apa7": "apa", "apa 7": "apa", "apa7th": "apa", "apa 7th": "apa",
    "ieee": "ieee", "mla": "mla", "mla9": "mla", "chicago": "chicago",
}


def norm_style(s):
    k = clean(str(s or "")).lower().replace("_", " ").strip()
    k2 = k.replace(" ", "")
    if k in _STYLE_ALIASES:
        return _STYLE_ALIASES[k]
    if k2 in _STYLE_ALIASES:
        return _STYLE_ALIASES[k2]
    if "7714" in k or "国标" in k:
        return "gb7714"
    if "apa" in k:
        return "apa"
    if "ieee" in k:
        return "ieee"
    if "mla" in k:
        return "mla"
    if "chicago" in k or "芝加哥" in k:
        return "chicago"
    return "gb7714"


def format_reference(ref, style="gb7714", number=None):
    st = norm_style(style)
    try:
        return STYLES[st]["fn"](ref, number)
    except Exception:
        return (f"[{number}] " if number is not None else "") + clean(ref.get("title"))


def intext_key(ref):
    """Author-year short form used by 著者-出版年制."""
    fam = first_author_surname(ref)
    n = len(authors_list(ref))
    yr = ref.get("year") or "n.d."
    lang = ref.get("lang", "en")
    if not fam:
        return f"({yr})"
    if lang == "zh":
        base = fam if n == 1 else (fam + "等" if n <= 3 else fam + "等")
        return f"（{base}，{yr}）" if n > 1 else f"（{fam}，{yr}）"
    base = fam if n == 1 else (f"{fam} & {first_author_surname({'authors': authors_list(ref)[1:2]})}"
                               if n == 2 else f"{fam} et al.")
    return f"({base}, {yr})"


# --------------------------------------------------------------------------
# export formats
# --------------------------------------------------------------------------

def _bib_escape(s):
    return clean(s).replace("{", "(").replace("}", ")").replace("\\", "")


def bib_citekey(ref, used=None):
    fam = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff]", "", first_author_surname(ref) or "anon")
    yr = ref.get("year") or "nd"
    is_cjk = bool(CJK_RE.search(fam))
    tail = "" if is_cjk else re.sub(r"[^A-Za-z0-9]", "",
                                    (clean(ref.get("title")) or "untitled").split()[0].lower())[:5]
    base = f"{fam}{yr}{tail}" or f"ref{yr}"
    if not used:
        return base
    k, i = base, 0
    while k in used:
        i += 1
        k = base + chr(96 + i)
    used.add(k)
    return k


def to_bibtex(ref, number=None, citekey=None):
    etype = BIBTEX_OF_TYPE.get(ref.get("type", "other"), "misc")
    citekey = citekey or bib_citekey(ref)
    fields = []
    au = authors_list(ref)
    if au:
        fields.append(("author", " and ".join(
            (a.get("family", "") + ", " + a.get("given", "")).strip(", ")
            if ref.get("lang") != "zh" else (a.get("family", "") + a.get("given", ""))
            for a in au)))
    fields.append(("title", ref.get("title", "")))
    if ref.get("container"):
        fields.append(("journal" if etype == "article" else "booktitle", ref["container"]))
    for k, f in (("year", "year"), ("volume", "volume"), ("issue", "number"),
                 ("pages", "pages"), ("publisher", "publisher"), ("place", "address"),
                 ("doi", "doi"), ("url", "url"), ("abstract", "abstract")):
        if ref.get(k):
            v = ref[k]
            if k == "pages":
                v = str(v).replace("-", "--")
            fields.append((f, v))
    if ref.get("keywords"):
        fields.append(("keywords", ", ".join(ref["keywords"])))
    body = ",\n  ".join(f"{k} = {{{_bib_escape(v)}}}" for k, v in fields if v not in (None, ""))
    return f"@{etype}{{{citekey},\n  {body}\n}}"


def to_ris(ref, number=None):
    lines = [f"TY  - {RIS_OF_TYPE.get(ref.get('type','other'),'GEN')}"]
    for a in authors_list(ref):
        fam = a.get("family", "")
        giv = a.get("given", "")
        lines.append(f"AU  - {fam + ', ' + giv if (fam and giv and ref.get('lang') != 'zh') else fam + giv}")
    lines.append(f"TI  - {clean(ref.get('title'))}")
    if ref.get("container"):
        lines.append(f"JO  - {ref['container']}")
    if ref.get("year"):
        lines.append(f"PY  - {ref['year']}")
    for k, tag in (("volume", "VL"), ("issue", "IS"), ("page_start", "SP"),
                   ("page_end", "EP"), ("doi", "DO"), ("url", "UR"),
                   ("publisher", "PB"), ("place", "CY"), ("abstract", "AB")):
        if ref.get(k):
            lines.append(f"{tag}  - {ref[k]}")
    for kw in ref.get("keywords") or []:
        lines.append(f"KW  - {kw}")
    lines.append("ER  - ")
    return "\n".join(lines)


def to_enw(ref, number=None):
    lines = [f"%0 {ENW_OF_TYPE.get(ref.get('type','other'),'Generic')}"]
    for a in authors_list(ref):
        fam, giv = a.get("family", ""), a.get("given", "")
        lines.append(f"%A {fam + ', ' + giv if (fam and giv and ref.get('lang') != 'zh') else fam + giv}")
    lines.append(f"%T {clean(ref.get('title'))}")
    if ref.get("container"):
        lines.append(f"%J {ref['container']}")
    if ref.get("year"):
        lines.append(f"%D {ref['year']}")
    for k, tag in (("volume", "V"), ("issue", "N"), ("pages", "P"), ("doi", "R"),
                   ("url", "U"), ("publisher", "I"), ("place", "C"), ("abstract", "X")):
        if ref.get(k):
            lines.append(f"%{tag} {ref[k]}")
    return "\n".join(lines)


def export_list(refs, fmt="bibtex"):
    if fmt == "bibtex":
        used = set()
        return "\n\n".join(to_bibtex(r, i + 1, bib_citekey(r, used))
                            for i, r in enumerate(refs))
    if fmt == "ris":
        return "\n\n".join(to_ris(r, i + 1) for i, r in enumerate(refs))
    if fmt == "endnote" or fmt == "enw":
        return "\n\n".join(to_enw(r, i + 1) for i, r in enumerate(refs))
    if fmt == "json":
        return json.dumps(refs, ensure_ascii=False, indent=2)
    return "\n".join(format_reference(r, fmt, i + 1) for i, r in enumerate(refs))


# --------------------------------------------------------------------------
# bilingual term lexicon (retrieval only; never touches bibliographic fields)
# --------------------------------------------------------------------------

_LEX_CACHE = {}


def lexicon_paths():
    env = os.environ.get("CITEKIT_LEXICON")
    here = os.path.dirname(os.path.abspath(__file__))
    cands = [env] if env else []
    cands += [
        os.path.join(here, "..", "resources", "lexicon_zh_en.txt"),
        os.path.join(here, "resources", "lexicon_zh_en.txt"),
        os.path.join(here, "lexicon_zh_en.txt"),
        os.path.join(os.getcwd(), "resources", "lexicon_zh_en.txt"),
    ]
    return [os.path.normpath(p) for p in cands if p]


def load_lexicon(path=None):
    key = path or "default"
    if key in _LEX_CACHE:
        return _LEX_CACHE[key]
    p = path or next((x for x in lexicon_paths() if os.path.isfile(x)), None)
    zh2en, en2zh = {}, {}
    if p and os.path.isfile(p):
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.rstrip("\n")
                if not line or line.lstrip().startswith("#") or "\t" not in line:
                    continue
                zh, ens = line.split("\t", 1)
                zh = zh.strip()
                if not zh:
                    continue
                terms = [t.strip().lower() for t in ens.split(",") if t.strip()]
                zh2en.setdefault(zh, []).extend(terms)
                for t in terms:
                    en2zh.setdefault(t, []).append(zh)
    lex = {"zh2en": zh2en, "en2zh": en2zh, "path": p, "size": len(zh2en)}
    _LEX_CACHE[key] = lex
    return lex


def query_expansion(query, lex):
    """Terms in the query that bridge to the other language."""
    ens, zhs = set(), set()
    if not lex:
        return ens, zhs
    for zh, terms in lex["zh2en"].items():
        if len(zh) >= 2 and zh in query:
            ens.update(terms)
    for tok in re.findall(r"[a-z][a-z\-]{2,}", (query or "").lower()):
        for z in lex["en2zh"].get(tok, ()):
            zhs.add(z)
    return ens, zhs


def xling_score(ens, zhs, doc_tokens, doc_text):
    """How well a query's cross-language terms are evidenced by a record."""
    dtok = set(doc_tokens)
    dtext = (doc_text or "").lower()
    hits = total = 0
    for e in ens:
        total += 1
        if e in dtok or (" " in e and e in dtext):
            hits += 1
    if total == 0:
        for z in zhs:
            total += 1
            if len(z) >= 2 and z in dtext:
                hits += 1
    if total == 0 or hits < 2:
        return 0.0, ""
    # saturating score: each evidenced cross-language term adds evidence, but a
    # long expansion list must not dilute a genuine match to zero
    return min(0.60, 0.09 * hits + 0.04), f"术语对译命中 {hits} 项（共 {total} 项候选）"
