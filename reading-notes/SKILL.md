---
name: reading-notes
description: 把一篇真实论文（PDF/DOCX/TXT）变成与论文原有章节对齐、字段齐备、每条论断都能回到原文页码与引文的结构化笔记。用于文献总结、章节摘要、论文卡片、知识点提取、证据锚点核验；当用户给出论文文件或要求“读书笔记 / 文献汇报 / 结构化笔记 / 这篇论文讲了什么并给出处”时使用。
---

# reading-notes：章节对齐、可回原文的结构化论文笔记

## 1. 这个 Skill 解决什么问题

通用 Agent 读论文的通病是：写成一篇“通读摘要”，看起来完整，但

- 骨架不是论文自己的章节，而是“背景—方法—结论”模板；
- 数字、条件、局限被压缩掉，结论成立的前提消失；
- 说“见第 3 节”却指不回具体段落，无法复核。

本 Skill 把流程拆成两段：**脚本负责读得准、切得对、指得回；模型负责判断与表述**。
模型直接引用底稿已有句子 ID——页码与引文由脚本从原文回填，
所以每条笔记天然带锚点，且可以用一条命令独立复核。

## 2. 何时使用 / 何时不用

适用：

- 单个 PDF / DOCX / TXT 论文，需要章节级笔记、论文卡片、知识点、证据链；
- 需要把多篇论文按同一字段并排比较（字段固定，见 §6）；
- 需要“结论能回到原文”的交付物（审稿、汇报、综述素材）。

不适用（请直接说明，不要硬套）：

- 只要翻译：只需 `prepare.py` 产出 `brief.md` 后逐段翻译，不必组装；
- 只要一句话结论：直接读 `brief.md` 的 Abstract 段即可；
- 加密 PDF、纯图片无 OCR 环境：脚本会返回 `blocked` 或 `partial`，不要伪造文本。

## 3. 三条命令（完整流程）

工作目录约定：输入 `/input`，中间产物 `/app/work`，交付 `/app/output`。
本 Skill 的安装目录记为 `SKILL_DIR`（评测环境为 `/skills/weekly-skill`）。
所有命令都通过 `run.py` 调用，因此不要求当前目录是 Skill 目录；`python3` 不存在时用 `python`。

```bash
SKILL_DIR=/skills/weekly-skill

# 1) 抽取 + 切章 + 切句 + 生成底稿（约 5–30 秒，取决于页数与是否含表格）
python3 "$SKILL_DIR/scripts/run.py" prepare --input /input --work /app/work

# 2) 阅读 /app/work/brief.md，按 templates/notes.schema.json 写 /app/work/notes.json
#    这一步是模型唯一的写作环节，只写「论断 + 引用哪些句子 ID」

# 3) 组装 + 回填锚点 + 校验 + 渲染
python3 "$SKILL_DIR/scripts/run.py" assemble --work /app/work --notes /app/work/notes.json \
        --output /app/output --case /input/case.json --task /input/task.md

# 4) 独立复核（不信任上一步的自述，重算锚点与数值）
python3 "$SKILL_DIR/scripts/run.py" verify --result /app/output/result.json --work /app/work \
        --case /input/case.json --task /input/task.md --strict
```

第 4 步返回非 0 时：对照原句核查 `missing_anchor` / `numeric_mismatch`，修正笔记中的错误数字或不匹配的引用，重跑第 3、4 步。通常一轮即可清零。

时间预算：15 页论文约 15 秒完成第 1 步，第 3、4 步各 1 秒以内；
`prepare.py` 的 `--per-section`（每章展开句数，默认 14）与 `--budget`（底稿字符上限，默认 24000）
控制底稿大小。阅读底稿时先核对方法、结果、讨论与局限的章节覆盖。index.json 的 digest_coverage 记录各章节展开句数。缺少关键证据时按章节 ID 从 units.jsonl 查原句。

## 4. 输入与输出

### 输入

| 位置 | 内容 | 处理 |
|---|---|---|
| `/input/case.json` | 案例配置，可能含 `case_id`、`output_contract` | `prepare.py` 记录键名；`assemble.py` 解析契约 |
| `/input/task.md` | 人读的任务说明，可能用表格列出字段 | 契约解析会读表头含“字段/field/输出”的表 |
| `/input/*.pdf` 等 | 论文本体（可能多份） | 优先采用案例声明的主论文路径。未声明时按材料列表和文件大小选正文，其余记为候选 |

材料缺失、加密、无文本层时，脚本写 `index.json: {"status":"blocked","reason":...}` 并以非 0 退出；
此时不要编造内容，按 §8 如实报告。

### 输出（`/app/output`）

| 文件 | 用途 |
|---|---|
| `result.json` | 主交付：规范结构 + 契约字段镜像 + 校验统计 |
| `notes.md` | 人读笔记（可打印），每条结论后附 `↳ p.X ¶Y [ID] “原文”` |
| `notes.html` | 同上，自包含样式，便于预览与打印 |
| `anchors.jsonl` | 每条锚点一行，供逐条核对 |
| `verification.json` | 锚点明细与统计 |
| `run_log.md` | 运行记录、耗时、覆盖情况、改动说明 |

`result.json` 顶层固定包含：

```json
{"case_id","status","skill","input","paper_card","sections","knowledge_points",
 "summary","translation","evidence","verification","uncertainty","run","contract"}
```

`status` 只有三种：`success`（必填字段齐、锚点率 ≥0.95、无编造数字）、
`partial`（有缺项或校验未过，`uncertainty` 说明原因）、`blocked`（读不到正文）。

契约字段（`case.json` 的 `output_contract` 或 `task.md` 表格）会被**镜像到顶层**，
案例专有字段可从真实材料补入 notes.json 的 `contract_values`，字段名需与原契约一致。论断可用 `{"text":"…","evidence":["S3#1"]}` 保留依据；字段类型按案例规定。映射关系写在 `result.contract.mapping`，未识别的字段列入 `unmapped` 并置空——
宁可显式空着，也不塞无关内容。

## 5. 模型怎么写 notes.json

只允许两种写法：字段是字符串，或字段是 `{"text": "...", "evidence": ["S3#12"]}`。
`evidence` 里的 ID 必须来自 `brief.md`（`units.jsonl` 的全集），不要自造。
顶层 `"_run"` 照抄 `brief.md` 第 2 行 `run:` 后的指纹：`assemble.py` 用它确认笔记与底稿出自同一次
`prepare`（重跑 prepare 后句子 ID 会变，旧笔记会张冠李戴）。

```json
{
  "_run": "70df9106484b",
  "paper_card": {
    "research_question": {"text": "……", "evidence": ["S1#4", "S1#6"]},
    "data":              {"text": "……", "evidence": ["S5#2"]},
    "method":            {"text": "……", "evidence": ["S3#6"]},
    "key_findings":      {"text": "……", "evidence": ["S6#1", "S0#5"]},
    "limitations":       {"text": "", "status": "not_reported", "note": "已核对正文和讨论，作者未明确报告局限"},
    "preconditions":     {"text": "……", "evidence": ["S5#7", "S5#9"]}
  },
  "sections": [
    {"id": "S3", "purpose": {"text": "…", "evidence": ["S3#1"]},
     "method": {"text": "…", "evidence": ["S3#6"]},
     "result": {"text": "…", "evidence": ["S3#40"]},
     "key_points": [{"text": "…", "evidence": ["S3#12"]}]}
  ],
  "knowledge_points": [
    {"type": "method", "term": "多头注意力", "statement": "…", "evidence": ["S3#56"]}
  ],
  "summary": {"text": "按任务语言概述问题、方法、结果与边界", "evidence": ["S0#1", "S6#1"]},
  "uncertainty": [{"item": "局限", "why": "原文未报告", "where": "全文"}],
  "status": "success"
}
```

写作纪律（直接决定评分里的“结果正确性”）：

1. **数字只能来自所引句子**。脚本会把断言里的每个数值与引用句比对，跨语言写法已归一
   （`4.5 million` ≡ `450万`，`12 hours` ≡ `12小时`）。要写某个数字，就引含它的那句。
2. **章节只写该章实际说的**。某章没有“结果”，就把 `result` 留空并标 `not_reported`，
   不要用通用模板补满。
3. **局限与前提分开**：`limitations` 是作者承认的局限；`preconditions` 是“结论在什么条件下成立”，
   通常藏在方法节的数据规模、硬件、假设里。
4. **一条断言 1–3 个锚点**，优先“结果句 + 方法句”配对，便于复核因果。
5. **知识点数量按案例范围与实际证据确定**，`term` 用原文术语（英文原文就写英文），`statement` 一句话说清，
   同一概念不要拆成多条同义条目。
6. **摘要不要复述章节**，写“问题—做法—关键数字—边界”。

附录、参考文献、致谢、基金声明不进入底稿与章节笔记（`brief.md` 的 OUTLINE 仍列出它们，
`result.json` 里标 `not_covered` 并注明“附录”）；正文六章之外确需附录细节时，单独说明。

字段含义与判定标准见 `references/field-dictionary.md`；
锚点格式与校验规则见 `references/anchor-spec.md`。

## 6. 论文卡片字段（固定，便于多篇并排）

| 键 | 含义 | 优先取材章节 |
|---|---|---|
| `title` | 题目（脚本可回填） | 首页 |
| `research_question` | 要回答的问题/要填的空白 | Abstract、Introduction 末段 |
| `data` | 数据、样本、语料、实验对象与规模 | Method、Experiments |
| `method` | 方法/模型/干预，含关键超参 | Method |
| `key_findings` | 主要发现，带效应量与方向 | Results、Abstract |
| `limitations` | 作者承认的局限 | Discussion、Limitations |
| `preconditions` | 结论成立的前提（数据、硬件、假设、适用范围） | Method、Discussion |
| `contribution` | 声称的贡献 | Introduction、Conclusion |
| `conclusions` | 作者结论 | Conclusion |
| `future_work` | 后续工作 | Conclusion、Discussion |

`limitations` 与 `preconditions` 是本 Skill 与“通读摘要”最大的差别：前者防过度外推，
后者防把有条件结论当成普遍规律。二者都允许为空，但必须显式标 `not_reported` 并说明，
不能默默省略。

## 7. 锚点是怎么保证“找得回”的

- `units.jsonl` 里每句有唯一 ID（`S3#12` = 第 3 章第 12 句）、页码、块号、段落号、字符区间。
- 模型只写 ID；`assemble.py` 回填 `page / para / quote / ref`，并立即做一次子串校验。
- `verify.py` 的归一化会抹平全角半角、连字（ﬁ）、弯引号、破折号、行末断词与所有空白，
  因此“PDF 换行导致引文对不上”不会误报；真的对不上会标 `missing` 并给出最接近的页。
- `ref` 形如 `p.4 ¶2`，可直接翻到该页该段；`p.` 是 PDF 物理页序（从 1 开始），
  不是期刊印刷页码——两者不一致时以 PDF 页序为准，并在 `uncertainty` 说明。

## 8. 异常处理（必须如实报告，不得静默降级）

| 情况 | 脚本行为 | 你该怎么写 |
|---|---|---|
| 扫描件、无文本层 | `index.json` 标 `scanned_pages`；有 tesseract 才 OCR | 恢复失败时 `status=partial`，相关结论写“无法判断” |
| 加密/损坏/打不开 | `blocked` + `reason` | 直接报告无法读取，不猜测内容 |
| 双栏错序 | 内容流顺序错乱时按栏重排，`warnings` 记 `reordered_pages` | 抽查 1–2 段引文是否通顺，异常写进 `uncertainty` |
| 章节识别不足 | `structure=estimated`，按页切分 | 笔记标“章节为估计切分”，不要把页块当章节名 |
| 表格/公式缺失 | 表格区不入句库，只保留题注 | 只引用题注与正文对表格的描述，不臆造表内数字 |
| 超长论文 | `brief.md` 截断，`digest_truncated` | 用 `--per-section` 提高每章句数，或分章多次 prepare |
| 版面被重排/拆行 | 仅在“干净双栏且栏间来回切换”时触发，并记 `reordered_pages` | 抽查该页 1–2 句引文；逐页字母数字量与原文差 >3% 会报 `text_loss` |
| 图页词级排版 | 整页不入句库（题注保留），记 `visual_pages` | 该章标 `not_covered`，在 `uncertainty` 说明“图页无正文” |
| 笔记与底稿不同源 | `uncertainty` 出现 `notes_run_mismatch` | 重跑 prepare 并按新 `brief.md` 改引用 |
| 非中英文 | 语种标 `unknown` | 术语保留原文，必要时附中文解释 |
| 引用 ID 不存在 | 记入 `evidence.bad_ids` 并给相近 ID | 按提示改正；不要保留无效引用 |

## 9. 交付前自检

```bash
python3 "$SKILL_DIR/scripts/run.py" selftest     # 合成中英材料，验证整条链路（约 5 秒）
python3 "$SKILL_DIR/scripts/run.py" verify --result /app/output/result.json --work /app/work --strict
```

自检清单：

- [ ] `status` 与实际情况一致（有缺项就不要写 `success`）；
- [ ] `paper_card` 六个必填字段都有值或显式 `not_reported`；
- [ ] 每章至少 `purpose` + 一个实质字段，空章在 `uncertainty` 说明；
- [ ] `evidence.verified_rate ≥ 0.95`，`numeric_violations` 为空；
- [ ] `contract.unmapped` 为空，或已在 `uncertainty` 说明；
- [ ] `run_log.md` 记录了耗时、页数、覆盖章节数与改动说明。

## 10. 资源清单

| 路径 | 作用 |
|---|---|
| `scripts/run.py` | 统一入口：`prepare / assemble / verify / selftest`，不依赖 cwd |
| `scripts/prepare.py` | 抽取、切章、切句、生成 `brief.md`（阶段 1） |
| `scripts/assemble.py` | 笔记组装、锚点回填、渲染、契约镜像（阶段 2） |
| `scripts/verify_result.py` | 独立复核（重算锚点/数值/契约） |
| `scripts/selftest.py` | 无外部依赖的端到端自测 |
| `scripts/pdfx.py` | PDF/DOCX/TXT 抽取与双栏重排 |
| `scripts/sect.py` | 章节切分（版式 + 编号 + 篇名，含表头剔除） |
| `scripts/sent.py` | 切句、句子 ID、打分、数值归一 |
| `scripts/verify.py` | 锚点匹配、数值一致性、词汇支撑度 |
| `scripts/contract.py` | 输出契约解析与镜像 |
| `templates/notes.schema.json` | `notes.json` 的机器可读约束 |
| `templates/result.schema.json` | `result.json` 的字段与类型 |
| `references/` | 字段字典、锚点规范、失败模式、评分对照 |
| `examples/` | 最小示例（输入片段、notes.json、result 摘要），均标注“示例” |

依赖：Python ≥3.9；PDF 优先 PyMuPDF，缺失时退 `pdftotext`，再退纯文本；
DOCX 用标准库解析；OCR 仅在检测到扫描页且系统有 `tesseract` 时启用。
无网络依赖。

## 11. 已知限制

1. 章节识别依赖“字号/加粗/编号/篇名”四类信号。纯图片、无字体信息、且无编号的排版会退化为按页切分。
2. 表格只保留题注，不重建表内结构；跨页表格的数字请引用正文对该表的描述。
3. 公式以行内文本形式保留，上下标可能被压平（如 `dmodel`），引用时按原样保留，不改写。
4. 页序为 PDF 物理页；与期刊页码不一致时在 `uncertainty` 说明。
5. 词汇支撑度只是信号，不替代人工判断：`weak_support` 不自动判错，但应在复核时优先看。
