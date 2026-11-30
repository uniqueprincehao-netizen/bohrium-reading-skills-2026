# 示例说明（合成数据，非正式测试结果）

本目录只演示**调用方式与产物形态**。`input/` 的论文材料、6 篇文献、所有数字均为虚构，不对应任何真实论文；`worked_example/` 是在这份虚构输入上实际跑出来的工作产物。它不是平台固定案例的答案，也不能用来判断技能在真实案例上的效果。

## input/

| 文件 | 作用 |
|-|-|
| `case.json` | 用例描述：`case_id`、语言、体裁、引用格式、字数目标、`output_contract` 五个字段、材料清单 |
| `task.md` | 任务说明（写什么、多少字、什么格式） |
| `material_paper.txt` | 论文材料（摘要/方法/实验/表格/局限/参考文献表） |

## worked_example/

| 文件 | 由谁产生 | 说明 |
|-|-|-|
| `evidence_ledger.json` | Agent（从材料抄） | 11 条证据，正文数字的唯一来源 |
| `citation_ledger.json` | Agent | 6 篇文献，`verified` 均为 `abstract`（只读到材料 §2 的归纳，未读原文） |
| `comparison_matrix.md` | Agent | 3 组 × 6 列，每组带判词与接口词 |
| `gap_derivation.json` | Agent | 五步推导链，`strength: derived` |
| `contribution_binding.json` | Agent | 3 条贡献，各绑 1–3 个证据锚点 |
| `draft.md` | Agent | 引言 657 字 + 相关工作 566 字 + 参考文献 |
| `lint_report.json` | `lint.py` | 0 ERROR / 0 WARN，数字溯源率 1.0 |
| `result.json` | `build_result.py` | 含 `case_id` 与 `output_contract` 五个字段；路径已归一化为 `/app/...` |
| `change_log.md`、`uncertainties.md` | `build_result.py` | 改动/核验记录；输入层假设 |

## 复现

```bash
S=/path/to/intro-related-work
python3 $S/scripts/ingest.py --case $S/examples/input/case.json --input-dir $S/examples/input \
                          --work /tmp/w --out /tmp/o
cp $S/examples/worked_example/{evidence_ledger,citation_ledger,contribution_binding,gap_derivation}.json /tmp/w/
cp $S/examples/worked_example/{comparison_matrix,draft}.md /tmp/w/
python3 $S/scripts/run_all.py --case $S/examples/input/case.json --work /tmp/w --out /tmp/o
python3 $S/scripts/export.py --src /tmp/w/draft.md --out /tmp/o/draft.docx --format docx
python3 $S/scripts/export.py --src /tmp/w/draft.md --out /tmp/o/draft.tex  --format tex
```

## 这份示例里值得看的三个地方

1. **机检确实会拦**：同一份台账配一份「近年来…受到广泛关注 / 显著提升性能 / 时延降低 45% / [7] / (Smith et al., 2021)」的草稿，`lint.py` 报 7 ERROR / 18 WARN（套话密度、数字无源、贡献无锚点、引用不在册、空白未点明、篇幅不足）。换成 `draft.md` 后清零。
2. **摘要级文献被如实降级**：因为 6 篇都只读到摘要/二手归纳，`result.json.limits` 与 `human_confirmation` 各记一条，提醒作者对原文复核——不会因为机检通过就装作读过全文。
3. **空白是算出来的**：`gap_derivation.json` 的 `from_works` 指向矩阵里三条路线各自的代表工作，`shared_limitation` 对应表 3 的两列代价；删掉任何一步，`gap_chain_broken` 即报 ERROR。
