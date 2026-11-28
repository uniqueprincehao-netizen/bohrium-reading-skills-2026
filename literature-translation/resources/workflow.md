# 命令手册（workflow）

`SKILL=/skills/weekly-skill`；输入在 `/input`，中间态 `/app/work`，交付 `/app/output`。
所有命令只用标准库，失败会打印 JSON 原因，不会静默跳过。

## 1. 一轮完整调用

```bash
SKILL=/skills/weekly-skill

# 0) 抽取 + 分段（无文本层时先 ocr，再 --text-override 重跑）
python3 $SKILL/scripts/litpipe.py prep  --input /input --work /app/work --output /app/output

# 1) 看分段是否可信（阅读顺序、标题/图注归类、断段）
sed -n '1,60p' /app/work/units.preview.md

# 2) 术语：候选 → 人工/模型给译名 → 锁定
python3 $SKILL/scripts/litpipe.py terms --work /app/work --top 60
cat /app/work/terms.context.md
head -40 /app/work/terms.todo.tsv
#   写 /app/work/terms.agent.tsv（source<TAB>target），然后：
python3 $SKILL/scripts/litpipe.py lock  --work /app/work --output /app/output \
        --glossary /app/work/terms.agent.tsv --accept-seeds

# 3) 分批 + 逐批回收
python3 $SKILL/scripts/litpipe.py batch --work /app/work --target-words 900 --max-units 14
python3 $SKILL/scripts/litpipe.py ingest --work /app/work \
        --batch /app/work/batches/B001.json --result /app/work/batches/B001.out.json

# 4) 中间装配（随时可跑，成本 0，保证有可交付物）
python3 $SKILL/scripts/litpipe.py assemble --work /app/work --output /app/output

# 5) 核验
python3 $SKILL/scripts/litpipe.py check --work /app/work --output /app/output

# 6) 术语回填（先看后写）
python3 $SKILL/scripts/litpipe.py fix --work /app/work
python3 $SKILL/scripts/litpipe.py fix --work /app/work --apply

# 7) 只重译被标记的段落（最多一轮）
python3 $SKILL/scripts/litpipe.py batch --work /app/work --redo-flagged --target-words 700
#   照第 3 步 ingest 回收

# 8) 最终装配
python3 $SKILL/scripts/litpipe.py assemble --work /app/work --output /app/output --final
```

## 2. 各步判读

| 命令 | 关键返回 | 判读 |
|---|---|---|
| `prep` | `blocked`、`text_layer`、`units`、`warnings` | `blocked=true` 先跑 `ocr`；`units=0` 但 `text_layer=ok` 说明格式不支持，先转换 |
| `ocr` | `results[].status`、`text`、`images` | `status=ocr` 时用返回的转写稿做 `prep --text-override`；`status=manual` 时按页图人工转写 |
| `terms` | `seeded`、`todo` | `todo` 取前 30–40 条；`seeded` 是核心词表命中，可批量确认 |
| `lock` | `locked`、`seed_locked` | `seed_locked>0` 会在报告中标"未人工确认" |
| `batch` | `batches`、`words`、`first` | `words/batches ≈ 700–1100` 为宜；过大调小 `--target-words` |
| `ingest` | `accepted`、`rejected`、`missing` | `rejected` 非空必须处理（id 错/空译），`missing` 是漏交的段 |
| `check` | 五项指标、`top_codes` | 先修 error（`NUM_MISSING`/`CIT_MISSING`/`TERM_MISSING`/`NEG_MISSING`） |
| `fix` | `changes`、`sample` | 默认 dry-run；`--apply` 后写入 `changes.jsonl` |
| `assemble` | `status`、`artifacts` | `partial` 时看 `needs_human` 是否已解释 |

## 3. 预算演算（以 6000 词、约 150 段为例）

| 项 | 计算 | 值 |
|---|---|---|
| 抽取+分段 | 脚本 | 0 请求，约 5 s |
| 术语判定 | 1 次（读 60 条候选 + 语境） | 1 |
| 分批 | 6000 词 ÷ 900 词/批 ≈ 7 批 | 7 |
| 修译 | error 段约 30–60 段，1 批 | 1–2 |
| 装配/核验 | 脚本 | 0 |
| **合计** | | **约 9–10 次，约 400–600 s** |

余量用来处理：某批返回非法 JSON（重发 1 次）、图片公式需人读（+1 次）、契约字段需要摘要（+1 次）。

**超预算时的降级顺序**：限定章节（`--scope-sections`）→ 降低批大小 → 只译 `abstract/results/conclusion` → `status=partial` 并写明未译范围。不允许"译一半就交整篇"。

## 4. 最小调用示例（示例，非正式案例结果）

输入（`/app/work/batches/B001.json` 节选）：

```json
{
  "batch_id": "B001",
  "units": [
    {"unit_id": "U0004", "anchor": "p.1 ¶2", "kind": "body",
     "source": "The samples were sintered at 1450 °C for 2 h, and the mean pore size was 18.5 μm.",
     "context_before": "", "context_after": "Previous work reported ..."}
  ],
  "glossary": [{"source": "permeability", "target": "渗透率", "abbr": ""}]
}
```

模型应输出（只输出 JSON）：

```json
{"batch_id": "B001",
 "translations": [
   {"unit_id": "U0004",
    "translation": "样品在 1450 °C 下烧结 2 h，平均孔径为 18.5 μm。",
    "notes": ""}
 ]}
```

回收：

```bash
python3 $SKILL/scripts/litpipe.py ingest --work /app/work \
        --batch /app/work/batches/B001.json --result /app/work/batches/B001.out.json
# → {"ok": true, "accepted": 1, "rejected": [], "missing": [], "total_translated": 1}
```

## 5. 断点续跑

`/app/work` 是唯一状态源，随时可以停：

| 文件 | 作用 |
|---|---|
| `meta.json` | 案例信息、语言、范围、契约、起始时间 |
| `units.jsonl` | 分段结果（含锚点、类型、passthrough 标记） |
| `translations.jsonl` | 已回收译文（按 unit 覆盖，最新为准） |
| `terms.locked.tsv` | 锁定术语表 |
| `batches/index.json` | 批次清单与进度 |
| `qa_issues.json` / `qa_summary.json` | 最近一次核验 |
| `changes.jsonl` | 术语改译/回填留痕 |
| `ocr_plan.json` | 需 OCR 的文档与页 |

重跑 `prep` 会重建分段（`unit_id` 可能变化），因此**先 `prep` 后翻译**；翻译之后不要再 `prep`，除非接受重译。

## 6. 常见问题

| 现象 | 原因 | 处理 |
|---|---|---|
| `blocked=true`，`units=0` | 扫描件无文本层 | `litpipe.py ocr` → 转写稿 → `prep --text-override`；无 tesseract 时按页图人工转写 |
| 双栏顺序错乱 | 该页块太少，栏式判定不稳 | 看 `units.preview.md`，必要时 `--scope-pages` 逐页处理并手工调整译文顺序 |
| `ingest` 报 `unit_id 不属于该批次` | 用了旧批次文件或手改了 id | 重新 `batch`，按新 batch 的 id 交 |
| `TERM_MISSING` 大面积出现 | 术语表把普通词锁成术语（如 section→节） | 从 `terms.locked.tsv` 删掉该行并重锁；核心词表本身不含结构词 |
| `NUM_MISSING` 集中在表格 | 表格数字被合并/省略 | 按行重译，保留 `|` 与每个数值 |
| `LEN_SHORT` 集中在图注 | 图注被压缩成一句 | 图注逐项译，保留编号与子图字母 |
| 输出被截断（16k 上限） | 单批太大 | `--target-words 700 --max-units 10` 重切 |

## 7. 扩展与维护

- **加术语**：直接编辑 `resources/glossary_core.txt`（`confidence=high|medium`），或写 `terms.agent.tsv` 覆盖；不要改脚本里的规则。
- **加异译**：编辑 `resources/term_variants.txt`（`source canonical variant`），`fix` 会用它回填。
- **调阈值**：`checks.py` 里 `LEN_SHORT`（0.85）、`LEN_LONG`（3.2）是经验值，换语种/领域时按语料重估。
- **换领域**：`terms --core <your_glossary.tsv>` 可以换成学科专用表，接口不变。
- **自检**：`python3 $SKILL/scripts/litpipe.py selftest` 用自撰材料跑通全链路，并断言三个检查码（`NUM_MISSING`/`TERM_VARIANT`/`CIT_MISSING`）确实能触发。改脚本后先跑它。
