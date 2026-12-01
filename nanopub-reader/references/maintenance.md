# 维护 / Maintenance

## 1. 版本

| 项 | 值 | 位置 |
|-|-|-|
| Skill 版本 | `1.3.0` | `SKILL.md` frontmatter `metadata.version`，本文件 |
| 方法版本 | `atomic-decomposition-v3` | `scripts/np_common.py: METHOD_VERSION` |
| 结果 schema | `np-reader/result/1.0` | `scripts/np_common.py: SCHEMA_VERSION` |
| 词表版本 | `1.0.0`（2026-11-26） | `vocab/relations.yaml: version/updated` |
| 字段字典 | 与 schema 同步 | `references/field_dictionary.md` |

**升版规则**：改匹配语义、句子切分、支持度公式、`nanopub_id` 构成 → 必升 `METHOD_VERSION`（否则历史 ID 漂移、跨运行去重失效）。只改文案、加旗标说明 → 升 Skill 版本即可。

## 2. 回归

提交前必跑：

```bash
python scripts/np_selfcheck.py     # 29 项，必须全 PASS
python -m py_compile scripts/*.py  # 语法
```

自检固件是**故意写错**的断言集（`tests/flawed_claims.json`），它保护的是质量门而不是输出内容。任何人改 `np_bind.py` / `np_validate.py` 后，只要有一条旗标不再触发，自检立刻红。

发布前建议再用一篇真实论文跑一次端到端（`np_run.py`），确认：状态为 success 或 partial、`nanopubs.jsonld` 可 `json.load`、`claims.csv` 行数 = claims 数、`figures/evidence/` 有高亮截图。

## 3. 扩展词表

新增一个关系：在 `vocab/relations.yaml` 的 `relations:` 下加一行，**四个字段必须一起给**：

```yaml
  CONTRAINDICATES:
    family: causal          # 只能是 family_strength 里已有的键，或同时新增该键
    strength: 4             # 0–4；与 family 语义一致
    label: contraindicates
    cues: [contraindicates, is contraindicated in]
```

- 若新增了 family，必须在 `family_strength` 与（若参与升级比较）`strength_axis` 里同步。
- 线索是**词边界**匹配、大小写不敏感、最长优先、区间不重叠。加入高频通用词（如 `show`、`find`）会让线索爆炸并降低信噪比，不要加。
- 加完跑自检；再抽 3 条真实断言看 `checks.relation.cues_found` 是否符合预期。

## 4. 调阈值

| 阈值 | 当前值 | 位置 | 调高的后果 |
|-|-|-|-|
| 锚点覆盖率告警线 | 0.60 | `np_bind.bind_claim` | 更多 `EVIDENCE_ANCHOR_MISSING` |
| 最小性判定线 | max(0.9, 整段覆盖) | 同上 | 更少 `EVIDENCE_NOT_MINIMAL` |
| supports 线 | 0.80 | `np_bind.classify` | 更少 supports |
| partially 线 | 0.55 | 同上 | 更多 insufficient |
| 模糊语折扣 | 0.08 | `np_validate.HEDGE_FACTOR` | 置信度更保守 |
| 正文词覆盖线 | 0.5 | `np_validate` 主体混淆 | 更多 `SUBJECT_CONFUSION` |

调阈值必须同时更新 `references/method.md` 的对应段落，否则文档与实现不一致——这比阈值本身更伤可用性。

## 5. 产物生命周期

- `work/` 里的 `doc.json` / `candidates.jsonl` / 中间 claims 是可重建的，可删。
- `output/` 里 `result.json` 是唯一权威；`nanopubs.*`、`claims.csv`、`figures/` 都是它的派生物。重跑时 `np_export` 会覆盖同名文件，但不会清理旧截图，**换论文请换 outdir 或先删 `figures/evidence/`**。
- `result.json` 里的路径是运行时绝对路径，跨机器搬移后失效；复核应以 `claims.csv` + `claim_id` 为准。

## 6. 已知待办

1. 表格数值若为矢量字形，目前只能定位到 caption。可接 `camelot`/`pdfplumber` 做表体抽取，但那会引入重依赖，暂不做。
2. 跨论文合并（同一 nanopub_id 的多次观测）未实现，只做去重不合并。
3. TriG/JSON-LD 未走 rdflib 校验，若要接入正式三元组库，建议先 `rdflib.Graph().parse()` 过一遍。
4. `authors` 依赖 PDF 首页启发式或读者在 draft 里补；机构版式特殊的论文容易漏。
