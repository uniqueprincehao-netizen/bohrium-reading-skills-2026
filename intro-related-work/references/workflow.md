# 全流程与检查点

本文件是 SKILL.md「快速路径」的展开版。只在遇到下列情况时读：材料很杂、文献很多（>15 篇）、需要解释某一步为什么这么做、或需要向他人交付过程记录。

## 0. 先定「写什么给谁看」（2 分钟，别跳过）

从 `case.json` + `task.md` 抄出这张卡，写进 `work/manifest.json.plan`：

```json
{
  "venue": "期刊/会议名或 unknown",
  "genre": "research article | letter | review | thesis chapter",
  "language": "zh | en",
  "citation_style": "author-year | numeric | unknown",
  "intro_words": 700,
  "related_work_words": 600,
  "must_cover": ["任务里点名的主题/方法族"],
  "audience": "同领域读者; 允许使用的未定义术语",
  "forbidden": ["任务里明确不要写的东西"]
}
```

字数没给时按体裁给默认：letter 450/350，research article 800/700，thesis chapter 1500/1200（词，中文按字×0.6 折算）。默认值要写进 `uncertainties`。

**检查点 C0**：`plan` 里 `venue`、`language`、`citation_style` 三项非空；`must_cover` 若为空，从材料标题与关键词补 2–3 条并标注为推断。

## 1. 抽材料（ingest）

```bash
python3 $S/scripts/ingest.py            # 默认 /input/case.json → /app/work
python3 $S/scripts/ingest.py --case ./input/case.json --work ./work
```

产出 `manifest.json`：材料逐个记 `path / kind / chars / pages / needs_ocr / text_path`。
- `chars/pages < 50` 视为扫描页，全篇扫描则标 `needs_ocr`，只用能读的部分并写进 `limits`。
- 单文件抽取上限 200k 字符，超出截断并记 `truncated:true`（正文写作时只信前文与结论页，不猜中段数据）。

**检查点 C1**：至少一份材料抽出了 >2000 字符；否则判定「材料不可读」，转异常处理分支，不要硬写。

## 2. 建证据台账（E）

目的：把「我们这篇论文做了什么」变成可引用的行。写作时**只允许**从这里取数字与事实。

必收五类（缺哪类就记一条 `gap`）：
1. **问题锚**：本文要解决的问题的一句话表述（引用材料原句）。
2. **方法骨架**：3–6 步，每步一个 `E` 条目，带小节定位。
3. **图表**：每个正文图/表一条，含编号、画的是什么、读法（哪个轴/哪组对比是关键）。
4. **实验设置**：数据、基线、指标、样本量、随机种子/重复次数（有多少写多少）。
5. **关键数字**：主结果与对照的差值、提升幅度、显著性。数字必须**原样抄**（含单位与小数位），不改写。

格式：

```json
{"id":"E7","kind":"table","locator":"Table 3, p.9","section":"4.2",
 "quote":"F1 rises from 0.81 to 0.87 on the held-out set","summary":"主结果 F1 0.81→0.87"}
```

**检查点 C2**：`E` 条目 ≥6，其中 `kind:"figure"|"table"` ≥1，`kind:"number"` ≥1；每条 `locator` 非空（能指回去）。

## 3. 建引文台账（C）

每篇准备引用的工作一行。字段与核验等级见 `citation-policy.md`。三个字段决定正文能写多硬：

- `finding`：**原文的结论**，用一句话，不加形容词。
- `conditions`：结论成立的条件（数据集/场景/假设）。写不出条件的，正文不许写「普遍」。
- `limitation` + `limitation_source`：`stated` 才能写「作者指出…」；`inferred` 只能写「we argue / 我们认为」。

**检查点 C3**：`C` 条目数 ≥ Related Work 段落数 × 2（每组至少 2 篇可比工作）；`verified:"unverified"` 的条目全部出现在人工确认清单里。

## 4. 分组 → 比较矩阵（M）

见 `grouping.md`。产物 `comparison_matrix.md` 是**表 + 组末判词**，不是散文。

**检查点 C4**：组数 2–3；每组 ≥2 篇；矩阵每一列在所有组里都填了（填不出的写 `n.r.` 而不是留空）；每组末句是「确立了什么／止步于哪」的二段式。

## 5. 空白推导（G）与贡献绑定（B）

见 `gap-and-contribution.md`。核心要求：空白是**算出来的**，不是宣布的。

```
矩阵第 i 列（共同局限）→ 这些工作都没覆盖的场景 S → S 为什么重要（技术约束/成本约束）
→ 我们用什么动作覆盖 S → 可被推翻的断言（在什么条件下、比什么、好多少）
```

**检查点 C5**：`gap_derivation.json` 五个字段齐全；`from_works` 里的键都在 C 台账中且真的出现在矩阵对应列；`strength` 为 `derived` 时才允许在正文写「现有工作均未…」。

## 6. 写正文（D）

顺序建议：先 Related Work（有矩阵支撑，最不容易跑偏），再背景，再空白段，最后贡献。

段落功能表（Introduction，5 段；少一段就说明缺哪块信息）：

| 段 | 功能 | 首句应该长什么样 | 常见失败 |
|-|-|-|-|
| P1 | 领域锚点 + 已确立的事实（带引文与数字） | 「X 在 Y 条件下可达到 Z（Author, Year）。」 | 「近年来 X 受到广泛关注」 |
| P2 | 具体未解问题（把领域缩到本文这个问题） | 「但在 W 场景下，A 与 B 不可同时满足（…）。」 | 只讲重要性，不讲具体缺口 |
| P3 | 为何现在可做（技术/数据/约束变化） | 「直到 C 出现，才使 D 成为可能（…）。」 | 「随着深度学习的发展」 |
| P4 | 我们做了什么（方法骨架，3–5 句，不带结果） | 「本文提出 M，它用 N 把 P 转成 Q。」 | 把结果、贡献提前混进来 |
| P5 | 贡献列表（3–4 条，每条绑证据） | 「(1) 我们给出…（第 3 节，图 2）。」 | 「首次」「显著优于」无支撑 |

Related Work：2–3 组段落 + 1 段定位（把矩阵的「止步于哪」接到本文的空白的同一个词上）。

写作细则与套话黑名单见 `style-rules.md`。

**检查点 C6**：段落数与字数落在 `plan` 的 ±25%；每个 Related Work 段落首句能被读成「一条路线的主张」。

## 7. 机检（L）与改稿

```bash
python3 $S/scripts/lint.py                       # 读 work/，写 work/lint_report.json
python3 $S/scripts/lint.py --strict              # WARN 也算失败，交付前跑一次
python3 $S/scripts/lint.py --lang en             # 语言切换后必须指定
```

处理顺序：`ERROR`（引文不在册、数字无源、贡献无锚、空白链断裂）→ `WARN`（套话、孤儿引文、分组过小、篇幅）。改完重跑，**最多 3 轮**；第 3 轮仍有 ERROR，就把它变成 `human_confirmation` 条目并在 `status` 上如实降级，不要假装通过。

**检查点 C7**：`lint_report.json.errors == 0`，或每条剩余错误都能在 `result.json.human_confirmation` 找到对应条目。

## 8. 出结果（R）

```bash
python3 $S/scripts/build_result.py                # 读 work/ + case.json → /app/output/result.json
```

`build_result.py` 会：
1. 把 `output_contract` 的每个字段逐一铺进 `result.json`（认不出的字段置 `null` 并列入人工确认）；
2. 复制 `draft.md` 到 `/app/output/draft.md`；
3. 汇总 `fact_source_map`（数字/引文/贡献三类来源）、`version_boundary`（改动差异、确认项、缺口、异常）、`verification`（命令 + 退出码 + 报告摘要）；
4. 写 `/app/output/change_log.md` 与 `/app/output/uncertainties.md`。

**检查点 C8**：`result.json` 能被 `python3 -c "import json;json.load(open('/app/output/result.json'))"` 解析；`case_id` 与输入一致；`status` 与实际完成度相符（部分完成就 `partial`，别写 `success`）。

## 时间与预算分配（900 s / 64 次请求的经验值）

| 阶段 | 请求数 | 时间 |
|-|-|-|
| 读 case + ingest + plan | 2 | 60 s |
| 证据台账（读材料） | 6–10 | 180 s |
| 引文台账（读参考文献/摘要） | 6–10 | 180 s |
| 矩阵 + 空白 + 贡献 | 3 | 90 s |
| 写正文（分两批：RW 一批、Intro 一批） | 4–6 | 180 s |
| lint + 改稿 ×2 | 4 | 120 s |
| build_result + 自查 | 2 | 60 s |

读到第 15 篇还没形成分组，就停下按现有材料分组（宁可 2 组 5 篇，不要 5 组各 1 篇），把「未覆盖的文献」写进 `limits`。
