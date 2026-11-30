# literature-translation

面向科研论文的**可复核翻译 Skill**：把论文译成中文，同时产出段落级双语对照、锁定术语表与质检报告。

- 作品定位：Bohrium 产品赛「阅读03｜文献翻译」参赛 Skill
- 运行形态：`SKILL.md` + 3 个 Python 脚本 + 术语/规则资源；在容器内由 Agent 调用，脚本不联网
- 设计原则：**段落边界、编号、术语由程序保证；模型只负责逐段翻译**

## 目录

```
SKILL.md                      技能入口：触发条件、五条硬规则、七步流程、预算、异常处置
scripts/
  packet.py                   两段式入口：prepare / deliver（SKILL.md 用的就是它）
  litpipe.py                  分步 CLI：prep/ocr/terms/lock/batch/ingest/check/fix/assemble/contract/selftest
  extract.py                  PDF/DOCX/TXT/MD/HTML 抽取、阅读顺序、清洗、分段、锚点
  checks.py                   六类核验、指标、术语回填
resources/
  glossary_core.txt           108 条核心术语（confidence=high/medium）
  term_variants.txt           39 组常见异译（回填与提示）
  style_guide.md              译法细则：数字单位、公式、编号、引用、否定与或然
  verify_rules.md             检查码、指标定义、判定边界、已知局限
  output_contract.md          result.json 字段、别名映射、状态语义
  workflow.md                 命令手册、预算演算、最小示例、排错
  example/                    自撰示例（输入 + 契约 + 示例输出，非正式案例答案）
GITHUB_URL.txt                作品公开链接
```

## 快速开始

```bash
python3 scripts/litpipe.py selftest        # 自检：合成材料跑通全链路并断言核验有效
python3 scripts/litpipe.py prep --input /input --work /app/work --output /app/output
python3 scripts/litpipe.py terms --work /app/work --top 60
python3 scripts/litpipe.py lock --work /app/work --output /app/output \
        --glossary /app/work/terms.agent.tsv --accept-seeds
python3 scripts/litpipe.py batch --work /app/work --target-words 900
#   逐批翻译 → ingest → check → fix → assemble --final
```

完整步骤见 `SKILL.md` 与 `resources/workflow.md`。

## 它比"直接让模型翻"多做了什么

| 能力 | 实现 | 可验证方式 |
|---|---|---|
| 跨页/跨栏不漏段 | 双栏阅读顺序判定 + 跨页断段拼接 + 稳定 `unit_id` | `units.preview.md` 与 `qa.coverage` |
| 术语真正被执行 | 候选抽取 → 锁定表 → 逐段强制比对 → 异译回填留痕 | `term_consistency`、`changes.jsonl` |
| 编号与引用不走样 | 数字/单位/公式/图表编号/文献标记的正则核验 | `number_fidelity`、`citation_fidelity` |
| 否定与或然不被改写 | 否定词、限定词、hedge 词表对照 + 过度断言检测 | `negation_ok`、`HEDGE_OVERCLAIM` |
| 每段可回查 | `p.X ¶Y` 锚点 + 原文片段 + 译注 | `result.json.evidence.anchors` |
| 异常不硬编 | 无文本层 → OCR 计划；公式为图 → 保留编号并标注 | `status=failed/partial` + `uncertainty` |

## 如何验证增益（可复现的 A/B）

同一篇论文、同一份术语表，比较"基础 Agent 直译"与"加载本 Skill"：

1. 两边都用本 Skill 的 `prep` 建立**同一套 unit**（保证段落口径一致）；
2. 基础 Agent 的输出按 `{"unit_id","translation"}` 写入结果文件，`ingest` 进副本 work 目录；
3. 两边分别跑 `check`，比较 `coverage`、`term_consistency`、`number_fidelity`、`citation_fidelity`、`negation_ok`。

指标由同一套确定性规则计算，差异只来自译文本身。`selftest` 已内置反向验证：故意制造术语异译、数字漏译、引用丢失，断言三个检查码必然触发（否则自检失败）——检查器不会"永远给满分"。

## 自检

```bash
python3 scripts/litpipe.py selftest
# → {"ok": true, "selftest": "PASS", "codes_detected": ["CIT_MISSING","NUM_MISSING","TERM_VARIANT", ...]}
```

自检用自撰的三段短文，故意制造"术语异译 / 数字漏译 / 引用丢失"，断言核验器能抓到；改脚本后必须先跑通。

## 限制

- 不评价文风，只保证可核查项（术语、编号、覆盖、否定关系）；
- 表格/公式为图片时只能保编号与位置，无法还原数值；
- 双栏阅读顺序为启发式，翻译前必须人工看一眼 `units.preview.md`；
- 参考文献默认整段保留原文；
- 单文件 ≤500KB、总计 ≤2MB、≤50 个文本文件（符合赛题资源约束）。

## 许可与来源

所有术语、规则与示例文本为本作品自撰；示例材料虚构，不对应任何真实论文。脚本仅依赖 Python 标准库，可选依赖 `pymupdf` / `pypdf` / `python-docx`。
