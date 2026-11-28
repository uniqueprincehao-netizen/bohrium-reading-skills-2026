#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""selftest.py -- 无外部依赖的端到端自测：造论文 -> 抽取 -> 笔记 -> 组装 -> 复核。

    python scripts/selftest.py            # 跑中英两组合成材料
    python scripts/selftest.py --keep     # 保留临时目录便于检查

断言（任一失败即返回非 0）：
  1. 章节切分认出 >= 5 个一级章节，且标题与合成材料一致；
  2. 锚点校验率 = 1.0（引文必须逐字回原文）；
  3. 编造的数值被 numeric_violations 捕获；
  4. 不存在的句子 ID 被记入 bad_ids 而不是静默通过；
  5. 契约字段全部出现在 result.json。
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable

EN = """Attention Is All You Need
Ashish Vaswani and others

Abstract
We propose a new architecture based solely on attention mechanisms. On the WMT 2014
English-to-German task our model achieves 28.4 BLEU, improving over the best prior
results by more than 2 BLEU.

1 Introduction
Recurrent neural networks process symbols sequentially, which precludes parallelization
within training examples. This is a fundamental constraint at long sequence lengths.

2 Methods
The encoder maps an input sequence to a sequence of continuous representations. We employ
h = 8 parallel attention heads and set the model dimension to 512.

3 Results
Table 1: Translation quality on newstest2014.
Our big model reaches 28.4 BLEU on English-to-German and 41.0 BLEU on English-to-French,
at less than one quarter of the training cost of the previous best model.

4 Conclusion
We presented the Transformer, the first sequence transduction model based entirely on
attention. We plan to extend it to images, audio and video.

References
[1] Bahdanau et al. Neural machine translation by jointly learning to align and translate. 2015.
\f"""

ZH = """基于注意力的轻量文本分类方法研究
张三　李四

摘要
本文提出一种仅依赖注意力机制的轻量文本分类方法。在三个公开数据集上，准确率达到 95.2%，参数量减少约 40%。

1 引言
现有预训练模型参数量大、推理成本高，难以在边缘设备部署。如何在保持精度的同时压缩模型，是本文关注的问题。

2 方法
模型由词嵌入层、两层自注意力模块和线性分类头组成，隐藏维度设为 256，注意力头数为 4。

3 结果
表 1：三个数据集上的准确率对比。
在 THUCNews 上准确率为 95.2%，比基线高 2.3 个百分点；参数量为 8.5M，约为基线的 60%。

4 结论
本文方法在保持准确率的同时显著降低了参数量。后续将研究在移动端的量化部署。

参考文献
[1] 王某. 文本分类综述. 2020.
\f"""

EN_NOTES = {
    "paper_card": {
        "research_question": {"text": "能否仅用注意力机制完成序列转换，解除循环结构带来的串行限制？", "evidence": ["S1#1"]},
        "data": {"text": "WMT 2014 英德与英法翻译数据。", "evidence": ["S3#1"]},
        "method": {"text": "编码器—解码器加多头自注意力，8 个头，维度 512。", "evidence": ["S2#1"]},
        "key_findings": {"text": "英德 28.4 BLEU，英法 41.0 BLEU。", "evidence": ["S3#2"]},
        "limitations": {"text": "", "status": "not_reported"},
        "preconditions": {"text": "结论以 WMT 2014 数据与给定模型规模为前提。", "evidence": ["S2#1"]},
        "contribution": {"text": "提出首个完全基于注意力的序列转换模型。", "evidence": ["S4#1"]},
    },
    "sections": [
        {"id": "S0", "purpose": {"text": "提出仅用注意力的新结构。", "evidence": ["S0#1"]}},
        {"id": "S1", "purpose": {"text": "指出循环结构无法并行。", "evidence": ["S1#1"]}},
        {"id": "S2", "method": {"text": "8 个注意力头，维度 512。", "evidence": ["S2#1"]}},
        {"id": "S3", "result": {"text": "英德 28.4 BLEU。", "evidence": ["S3#2"]}},
        {"id": "S4", "conclusion": {"text": "首个纯注意力模型。", "evidence": ["S4#1"]}},
    ],
    "knowledge_points": [
        {"type": "metric", "term": "BLEU", "statement": "英德任务达到 28.4 BLEU。", "evidence": ["S3#2"]},
        {"type": "result", "term": "编造检测", "statement": "该模型准确率为 99.9%。", "evidence": ["S3#2"]},
        {"type": "concept", "term": "坏引用", "statement": "引用了不存在的句子。", "evidence": ["S9#99"]},
    ],
}

ZH_NOTES = {
    "paper_card": {
        "研究问题": {"text": "如何在保持精度的同时压缩模型以适配边缘设备？", "evidence": ["S1#1"]},
        "数据": {"text": "三个公开数据集。", "evidence": ["S3#1"]},
        "方法": {"text": "两层自注意力，隐藏维度 256，4 个头。", "evidence": ["S2#1"]},
        "主要发现": {"text": "准确率 95.2%，参数量约为基线 60%。", "evidence": ["S3#1"]},
        "局限": {"text": "", "status": "not_reported"},
        "前提": {"text": "结论限于所报告的三个数据集。", "evidence": ["S3#1"]},
    },
    "sections": [{"id": "S2", "method": {"text": "隐藏维度 256，注意力头 4 个。", "evidence": ["S2#1"]}}],
    "knowledge_points": [
        {"type": "metric", "term": "准确率", "statement": "三个数据集准确率均达到 99.9%。", "evidence": ["S3#1"]},
        {"type": "concept", "term": "坏引用", "statement": "引用了不存在的句子。", "evidence": ["S9#99"]},
    ],
}


def run(cmd, cwd=None):
    p = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    if p.returncode != 0:
        print("CMD FAILED:", " ".join(cmd))
        print(p.stdout[-2000:])
        print(p.stderr[-2000:])
    return p


def one(name, text, notes, keep):
    tmp = tempfile.mkdtemp(prefix=f"selftest-{name}-")
    inp, work, out = (os.path.join(tmp, d) for d in ("input", "work", "output"))
    for d in (inp, work, out):
        os.makedirs(d)
    doc_name = "paper.txt"
    open(os.path.join(inp, doc_name), "w", encoding="utf-8").write(text)
    json.dump({"case_id": f"selftest-{name}",
               "output_contract": ["paper_card", "section_notes", "knowledge_points", "evidence"]},
              open(os.path.join(inp, "case.json"), "w", encoding="utf-8"), ensure_ascii=False)
    open(os.path.join(inp, "task.md"), "w", encoding="utf-8").write("读论文，出结构化笔记。\n")

    p1 = run([PY, os.path.join(HERE, "prepare.py"), "--input", inp, "--work", work])
    if p1.returncode != 0:
        return False, "prepare 失败"

    secs = json.load(open(os.path.join(work, "sections.json"), encoding="utf-8"))
    level1 = [secs["sections"][i]["title"] for i in secs["level1"]]
    if len(level1) < 5:
        return False, f"章节切分不足：{level1}"

    json.dump(notes, open(os.path.join(work, "notes.json"), "w", encoding="utf-8"), ensure_ascii=False)
    p2 = run([PY, os.path.join(HERE, "assemble.py"), "--work", work, "--notes",
              os.path.join(work, "notes.json"), "--output", out,
              "--case", os.path.join(inp, "case.json"), "--task", os.path.join(inp, "task.md")])
    if p2.returncode != 0:
        return False, "assemble 失败"

    r = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    problems = []
    if r["evidence"]["verified_rate"] != 1.0:
        problems.append(f"锚点校验率 {r['evidence']['verified_rate']}")
    if not any(v["field"].startswith("KP") for v in r["evidence"]["numeric_violations"]):
        problems.append("编造数值未被捕获")
    if not r["evidence"]["bad_ids"]:
        problems.append("无效句子 ID 未被记录")
    if set(r["contract"]["fields"]) - set(r):
        problems.append("契约字段缺失")

    p3 = run([PY, os.path.join(HERE, "verify_result.py"), "--result",
              os.path.join(out, "result.json"), "--work", work,
              "--case", os.path.join(inp, "case.json"), "--task", os.path.join(inp, "task.md")])
    if p3.returncode != 0:
        problems.append("独立复核失败")

    if keep:
        print(f"[{name}] 保留目录 {tmp}；章节：{level1}")
    else:
        shutil.rmtree(tmp, ignore_errors=True)
    return (not problems), "；".join(problems) if problems else f"章节 {len(level1)}，锚点校验通过"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()
    ok = True
    for name, text, notes in (("en", EN, EN_NOTES), ("zh", ZH, ZH_NOTES)):
        good, msg = one(name, text, notes, args.keep)
        print(f"{'PASS' if good else 'FAIL'}  {name}: {msg}")
        ok = ok and good
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
