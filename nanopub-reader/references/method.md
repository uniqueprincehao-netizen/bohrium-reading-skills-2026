# 方法与阈值 / Method

本文件说明"凭什么这么判"。目标是任何一条旗标都能被第三方用同样的输入复现出来。

---

## 1. 提取：定位是算出来的

1. 文本后端按序尝试：`pymupdf`（有 bbox）→ `pdfminer.six` → `pdftotext` → `pypdf`（都无 bbox）。任一后端抽出 > 200 字符即采用；全失败 → 退出码 3。
2. 规范化：NFKC → 连字（ﬁ/ﬂ/ffi…）→ 引号（"" '' «»）→ 破折号（– — − ‑ 软连字符）→ 不间断空格。此后所有偏移都是规范文本偏移。
3. 行拼接：同一 block 内相邻行用空格连接；上一行以 `-` 结尾时**不加分隔符**（`an-` + `nounced` = `an-nounced`），因此跨行断词不会引入空格。block 之间用换行分隔，但块尾为连字符时也不插换行。
4. 正文字号 = **按字符数加权**的众数（不是分位数）。用分位数会被脚注和代码块拉低，导致每一行正文都被误判成标题。
5. 标题判定需同时满足：短（≤8 词）、不像句子碎片（不以 `,;:` 结尾、不以 the/of/and 结尾）、且具备至少一个独立信号（全大写 / 编号 / 字号 ≥ 正文 ×1.08）。单词类标题（data、analysis、method…）必须带全大写或编号才算，防止把正文首词当标题。无字体信息（纯文本输入）时，编号即为充分信号。
6. 句切分：保守切分，遇已知缩写（et al.、e.g.、Fig.、vs.）、单个大写字母缩写、小数、括号内标点均不切。**按 block 切分，句子不跨 block**，避免标题被拼进正文句。
7. `figure`/`table` 章节标签：caption block 的 section 直接记为 `figure`/`table`，`object_id` 记 `figure 3` / `table 1`，供 `evidence_type=figure_table` 使用。

**副作用（须知）**：跨行断词的连字符会保留在文本里（`an-nounced`、`cre-ative`）。精确切片会带着它；匹配时靠"压缩匹配"忽略连字符，所以不影响定位，但 `quote` 里可能出现这种连字符，属正常。

---

## 2. 匹配：三级，全部给出证据

| 级别 | 做法 | 结果 |
|-|-|-|
| exact | 规范化引文在页面文本中直接 `find` | `match=exact`，覆盖率 1.0 |
| squeezed | 双方去掉所有非字母数字并小写，在索引映射上 `find`，再映射回规范偏移 | `match=squeezed`，覆盖率 1.0，分数 −0.02 |
| partial | 二分求引文的**最长可匹配前缀**，给出覆盖率与候选片段位置 | `EVIDENCE_PARTIAL_MATCH`（error），并附候选片段上下文 |
| none | 以上皆失败 | `EVIDENCE_NOT_FOUND`（error），不产生 evidence 条目 |

压缩匹配是的核心技巧：它对连字符、换行、标点差异、空格宽度全部免疫，同时通过索引映射保住精确字符偏移，因此"宽松匹配"不会牺牲可逆性。

---

## 3. 最小充分证据

1. 取覆盖片段的所有句子（*spanning sentences*）。
2. 计算每条断言的**锚点**：`subject` 与 `object` 的内容词（去停用词、长度 > 1）。
3. 若片段只跨 1 句 → 已最小。
4. 若跨多句 → 在跨到的句子里挑"锚点覆盖最高、长度最短"的一句；若该句覆盖率 ≥ max(0.9, 整段覆盖率)，则记 `minimal_span` 并抛 `EVIDENCE_NOT_MINIMAL`（info），给出建议片段与 anchor。
5. 反过来，锚点覆盖率 < 60% → `EVIDENCE_ANCHOR_MISSING`（warn），列出缺哪些词。这一条抓的是"引了半句，主体或客体其实在下一句"。

**代词规则**：主语是 `this meta-analysis` / `these data` 一类指代时，句子本身不含主体名词，锚点覆盖率必然低，正确做法是向前扩到主体首次出现的那句（可跨 2–3 句），而不是把 `subject` 改写成代词。

---

## 4. 关系升级判定

```
声明关系 → declared_family, declared_strength
片段线索 → cues_found（最长优先，区间不重叠）
若 declared_family 不在 strength_axis 内 → 跳过本判定（结构/方法/定量类不被"升级"）
否则 upgraded = declared_strength > max(strength of cue families on axis)
```
`ASSOCIATES_WITH`(1) → `CAUSES`(4) 必判升级；`ASSOCIATES_WITH` → `ENABLES`(3) 亦判升级；`DOMINATES`(3) → `HAS_VALUE`(1) 不判升级（方向相反不算"升级"，但会因线索不匹配而降低 `rel_s`）。

判升级时 `support` 强制降为 `partially_supports`，并把实际线索列表写进 `basis.cues_found`，便于对方复核"原文到底怎么说的"。

---

## 5. 其他判定

- **极性**：断言 `negative` 但片段无否定词 → `POLARITY_MISMATCH`；片段有否定而断言 `positive` → 同样报错（`NO_DIFFERENCE` 关系视为否定语义）。
- **数字**：断言里每个 `value` 必须能在片段中以字面形式（或作为英文数词：fifteen→15）找到；`10 803 231` 这类带空格千分位按字符串比对。找不到即 `NUMBER_NOT_IN_EVIDENCE`。
- **范围**：两组标记分开处理。人群/情境类（in mice、in vitro、among patients、n = 48）缺失 → `SCOPE_LOST`（warn）；对象分区类（in the provenance graph、in object position）在片段中出现 ≥2 个而断言一个都没点名 → `SCOPE_PARTITION_UNSTATED`（info）。
- **主体混淆**：断言主语内容词与片段词集（含复数折叠与连字符折叠）重合 < 50% → `SUBJECT_CONFUSION`。
- **引用当证据**：证据在 introduction/related work 且 `asserts_own_result` 为真 → `CITATION_AS_EVIDENCE`；validate 阶段再以 `OWN_RESULT_FROM_BACKGROUND` 复查一次（两处独立触发，避免只在一处漏掉）。
- **重复**：键 = (规范化 claim_text, relation, 排序后的 conditions)。只有三者全同才算重复；同一句话配不同条件是不同的断言。重复项被丢弃并在 `quality.dropped_duplicates` 与 `DUPLICATE_CLAIM` 里各记一次。
- **冲突**：同 (subject, relation, object) 组内出现不同极性或不同数值集合 → `CLAIM_CONFLICT`，两条都保留（不做仲裁，原文可能真的给了两个条件下的两个值）。

---

## 6. 确定性边界

- 同一 PDF + 同一 claims.draft.json + 同一 METHOD_VERSION ⇒ `doc.json`、locator、support_score、nanopub_id 完全一致（不含时间戳的字段）。
- `generated_at`、`run.seconds`、图片渲染是唯一会变的部分。
- 叙述性文字（`claim_text`）由模型产生，本 Skill 不保证两次运行措辞一致；保证的是"同一句断言 → 同一 nanopub_id"，所以去重按 ID 而非文本。

---

## 7. 复杂度

