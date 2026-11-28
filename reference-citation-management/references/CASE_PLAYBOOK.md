# 场景操作手册

五类固定任务，每类给出触发说法、命令、以及验收时要看哪个字段。全部命令假定 Skill 已装在
`/skills/weekly-skill`，输入在 `/input/case.json`，输出到 `/app/output`。

## 场景 A：插入引用并挂到正确的句子

**说法**：「这篇稿子很多论断没出处，帮我补引用」「这句话该引哪篇」「别都堆到段末」。

```bash
python /skills/weekly-skill/scripts/citekit.py run --input /input/case.json --out /app/output
```

看：

- `citation_plan[].anchor` — 应为 `clause_end` 或 `sentence_end`，且 `sentence` 正是承载论断的那句；
- `citation_plan[].inserted[].basis` — 为什么是这条，而不是同主题的另一条；
- `uncertainty` 里 `type=evidence_gap` — 哪些句子确实找不到来源（这些句不该硬引）。

判好坏的三个点：引用是否落在分句而不是段末；是否出现「一句话五条引用」的堆砌；
证据缺口是否被诚实列出而不是随便找一篇顶上。

## 场景 B：增删调序后连锁重编号

**说法**：「删掉第 3 条，后面的编号要跟着变」「第二章挪到第一章前面」「图表注里的编号也一起改」。

删除/调序在稿件里直接改（删掉那句引用、或调换章节顺序），再跑：

```bash
python /skills/weekly-skill/scripts/citekit.py run --input /input/case.json --out /app/output
```

看：

- `numbering.map` — 旧号→新号逐条对照，例如 `[{old:3,new:4},{old:7,new:3}]`；
- `verification.numbering_continuous` — 必须为 `true`；
- `change_log[].action=renumber` — 每处改号都有前值与后值；
- 成品里正文、`## 参考文献`、`注：…文献[n]`、附录引用是否同一个号。

不提供 `--no-renumber`：编号与列表必须同源，否则一定脱节。

## 场景 C：文献去重与条目归并

**说法**：「这 40 条里有一堆重复」「同一篇中文发了一次英文又发了一次」「预印本和正式版都进来了」。

```bash
python /skills/weekly-skill/scripts/citekit.py run --input /input/case.json --out /app/output --quiet
cat /app/output/dedup_report.md
```

看三张表：

1. **已合并** — 每组有判据与置信度。DOI 一致 0.99、题名+作者+年 0.95、预印本 0.84、双语 0.76。
2. **待人工确认** — 0.68 档，高度疑似但没有硬证据，**没有自动合并**。这才是安全的做法。
3. **判为不同文献** — 同名作者不同作品、Part I/II 分篇、DOI 冲突，都写明理由。

再看 `dedup.merged_detail[].conflicts`：卷期页冲突时保留了谁、弃用了谁、各自来自哪条记录。
误合并比漏合并严重，验收时优先看「有没有把两篇不同文章并成一条」。

## 场景 D：格式转换与字段补齐

**说法**：「换成 GB/T 7714」「要投 APA 7」「导一份 BibTeX 给 LaTeX 用」「CNKI 导出的 RIS 转国标」。

```bash
python /skills/weekly-skill/scripts/citekit.py format --input /input/case.json --style gb7714
python /skills/weekly-skill/scripts/citekit.py format --input /input/case.json --style apa
python /skills/weekly-skill/scripts/citekit.py format --input /input/case.json --fmt bibtex --out /app/output/refs.bib
```

看：

- 类型标志是否正确（`[J]/[M]/[C]//[D]/[R]/[S]/[P]/[N]/[EB/OL]`）；
- 中英混排：英文姓氏大写＋名首字母（`LIU Y`），中文连写（`李明`）；3 位以上加「等 / et al」；
- 题名与类型标志之间没有多余句点，标志后有一个空格再接刊名；
- DOI、卷、期、页是否随转换保留（转换不得丢字段）；
- 缺字段是否留空并报 `missing_*`，而不是补一个看起来合理的值。

## 场景 E：来源核验与正文—文献一致性

**说法**：「这几条是不是编的」「引的文献和这句话对得上吗」「帮我挑出没证据的句子」。

```bash
python /skills/weekly-skill/scripts/citekit.py run --input /input/case.json --out /app/output --quiet
cat /app/output/verification.md
```

看：

- `error` 是否为 0（DOI 语法、编号断裂、残留占位符）；
- `warn` 逐条：`existing_citation_mismatch`（原引用与句意不匹配）、
  `numeric_claim_unverified`（数字对不上摘要）、`weak_topical_match`（新引用太弱）；
- `verification.existing_citations` — 每句的匹配分明细，含最弱的那条；
- `uncertainty` — 证据缺口与需人工确认项。

**边界要说清**：离线只做语法、字段自洽、库内一致性、主题匹配四类检查；
DOI 能否真正解析、条目是否被撤稿，需要联网或人工到 Crossref/CNKI 确认。
脚本不会输出「已核实真实存在」这种话。

## 组合场景：一次交付全部

多数真实任务同时要求「补引用 + 去重 + 换格式 + 重编号 + 核验」。直接一次 `run` 即可，
产物里五份报告互相引用同一批 `key`，可逐条回溯。

验收顺序建议：先看 `status` 与 `contract_unmapped`，再看 `verification.counts.error`，
再看 `dedup.decisions` 有没有误合并，最后抽查 3 条 `citation_plan` 的落点与依据。
