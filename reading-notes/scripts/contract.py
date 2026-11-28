#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""contract.py -- 解析平台给的输出契约，并把结果镜像成契约字段。

平台每个案例的 output_contract 写法不同（对象、字符串列表、JSON Schema、
task.md 里的表格），笔记本身的结构不应随之摇摆。做法是：
先产出稳定的规范结构，再把规范结构映射到契约字段名，缺的字段显式标 unmapped。
"""

import json
import re

CANON_KEYS = ["case_id", "status", "paper_card", "sections", "knowledge_points",
              "evidence", "uncertainty", "summary", "markdown_notes", "translation", "run"]

SYNONYMS = {
    "paper_card": "paper_card", "papercard": "paper_card", "论文卡片": "paper_card",
    "论文卡": "paper_card", "卡片": "paper_card", "metadata": "paper_card",
    "section_notes": "sections", "sectionnotes": "sections", "sections": "sections",
    "章节笔记": "sections", "章节总结": "sections", "章节摘要": "sections", "sectionsummary": "sections",
    "knowledge_points": "knowledge_points", "knowledgepoints": "knowledge_points",
    "知识点": "knowledge_points", "kp": "knowledge_points", "key_points": "knowledge_points",
    "evidence": "evidence", "证据": "evidence", "锚点": "evidence", "anchors": "evidence",
    "anchor": "evidence", "citations": "evidence", "引用": "evidence",
    "summary": "summary", "摘要": "summary", "总结": "summary", "overview": "summary",
    "notes": "markdown_notes", "笔记": "markdown_notes", "markdown": "markdown_notes",
    "uncertainty": "uncertainty", "uncertainties": "uncertainty", "不确定": "uncertainty",
    "status": "status", "状态": "status",
    "case_id": "case_id", "caseid": "case_id",
    "translation": "translation", "翻译": "translation", "译文": "translation",
    "limitations": "paper_card.limitations", "局限": "paper_card.limitations",
    "research_question": "paper_card.research_question", "研究问题": "paper_card.research_question",
    "method": "paper_card.method", "方法": "paper_card.method",
    "data": "paper_card.data", "数据": "paper_card.data",
    "findings": "paper_card.key_findings", "主要发现": "paper_card.key_findings",
    "结果": "paper_card.key_findings",
}

FIELD_HINT = re.compile(r"字段|field|输出|output|结构|schema|键|key", re.I)


def _names_from(obj, depth=0):
    """把各种契约写法压平成字段名列表。"""
    if depth > 3 or obj is None:
        return []
    if isinstance(obj, str):
        out = []
        for line in obj.splitlines():
            line = line.strip(" \t-*|")
            if not line or len(line) > 60:
                continue
            name = re.split(r"[:：,，|（(]", line)[0].strip()
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_\.]{1,40}|[\u4e00-\u9fff]{2,12}", name):
                out.append(name)
        return out
    if isinstance(obj, list):
        out = []
        for it in obj:
            if isinstance(it, str):
                out.append(it.strip())
            elif isinstance(it, dict):
                for k in ("name", "field", "key", "id", "字段", "名称"):
                    if k in it and isinstance(it[k], str):
                        out.append(it[k].strip())
                        break
        return out
    if isinstance(obj, dict):
        if "properties" in obj and isinstance(obj["properties"], dict):
            return list(obj["properties"].keys())
        if "fields" in obj:
            return _names_from(obj["fields"], depth + 1)
        if "required" in obj and isinstance(obj["required"], list) and len(obj) <= 3:
            return [str(x) for x in obj["required"]]
        out = []
        for k, v in obj.items():
            if isinstance(v, (dict, list)) and k.lower() in ("output_contract", "outputcontract"):
                out.extend(_names_from(v, depth + 1))
            else:
                out.append(str(k))
        return out
    return []


def parse(case, task_md=""):
    """返回 {'fields':[...], 'source':'case.json#output_contract', 'raw':...}。"""
    found, source, raw = [], "", None
    if isinstance(case, dict):
        for key in ("output_contract", "outputContract", "outputs", "required_fields",
                    "result_fields", "contract", "expected_output"):
            if key in case:
                raw = case[key]
                found = _names_from(raw)
                source = f"case.json#{key}"
                break
        if not found:
            for key in ("task", "task_spec", "spec"):
                if key in case and isinstance(case[key], dict):
                    found = _names_from(case[key].get("output_contract"))
                    if found:
                        raw = case[key].get("output_contract")
                        source = f"case.json#{key}.output_contract"
                        break

    if not found and task_md:
        rows, in_table = [], False
        for line in task_md.splitlines():
            if line.strip().startswith("|"):
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                if not in_table and any(FIELD_HINT.search(c) for c in cells):
                    in_table = True
                    continue
                if in_table and not re.fullmatch(r"[\s\-:|]+", line.strip()):
                    if cells and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_\.]{1,40}|[\u4e00-\u9fff]{2,12}", cells[0]):
                        rows.append(cells[0])
            else:
                in_table = False
        if rows:
            found, source = rows, "task.md#table"

    seen, fields = set(), []
    for f in found:
        f = f.strip().strip("*`")
        if f and f.lower() not in seen:
            seen.add(f.lower())
            fields.append(f)
    return {"fields": fields, "source": source, "raw": raw}


def _get(result, path):
    cur = result
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def mirror(result, fields):
    """把规范结果镜像到契约字段；返回 (mirrored, mapping)。"""
    mirrored, mapping, unmapped = {}, {}, []
    for f in fields:
        key = SYNONYMS.get(f.lower().replace(" ", "_"), SYNONYMS.get(f.lower(), None))
        val = None
        if key:
            val = _get(result, key)
        if val is None and f in result:
            val = result[f]
        if val is None:
            for ck in ("paper_card",):
                card = result.get(ck) or {}
                if isinstance(card, dict) and f in card:
                    val = card[f]
                    key = f"{ck}.{f}"
                    break
        if val is None:
            unmapped.append(f)
            mirrored[f] = None
            continue
        mirrored[f] = val
        mapping[f] = key
    return mirrored, {"mapping": mapping, "unmapped": unmapped}


def dumps(obj, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
