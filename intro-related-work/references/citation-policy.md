# 引文政策：元数据、核验等级、格式

引用出错的代价不对称：写少一条引用是遗憾，编一条元数据是学术不端。本文件规定**什么可以写、写到什么程度、写不出来怎么办**。

## 1. 三个核验等级（决定正文能说多硬）

| `verified` | 含义 | 正文允许 | 禁止 |
|-|-|-|-|
| `fulltext` | 读过全文（PDF/HTML） | 转述结论、方法细节、作者自陈局限、给页码 | — |
| `abstract` | 只读摘要 | 转述其声称的结论，须加「其摘要称」或只写结论不写机制 | 写方法细节、写作者局限 |
| `metadata` | 只见书目信息（标题/作者/年份/期刊） | 只能作为「同类工作存在」的例证，放在并列引用里 | 转述结论、写机制、写局限 |
| `unverified` | 来自二手转述/无法定位 | 仅在无替代时使用，并列入人工确认 | 给 DOI、卷期、页码 |

`limitation_source` 独立于 `verified`：只有 `verified:"fulltext"` 且原文确实写了，才能 `limitation_source:"stated"`。其余一律 `inferred`，正文用「we argue / 我们认为」。

## 2. 元数据字段与填写来源

```json
{"key":"chen2023rolling","authors":"Chen, L.; Wang, H.","year":2023,
 "title":"Rolling-horizon scheduling under stochastic arrivals",
 "venue":"European Journal of Operational Research","volume":"305","issue":"2","pages":"441-458",
 "doi":"10.1016/j.ejor.2022.09.014","verified":"fulltext",
 "finding":"滚动时域可将在线到达的平均成本控制在离线最优的 6% 以内",
 "conditions":"泊松到达、单机、目标为 makespan",
 "limitation":"未处理多资源耦合","limitation_source":"stated"}
```

- `key` 命名：`第一作者姓+年份+主题词`，全小写无空格（`chen2023rolling`）。中文文献：`作者拼音+年份+主题`（`li2022lugang`）。
- `authors`：≤3 人全列，>3 人写 `et al.`（英文）/ `等`（中文）。**不要**凭记忆补全名字首字母。
- `year`：用正式出版年；online-first 与正式卷期年不同时，取卷期年并在 `notes` 记 online 年。
- `doi`：只在材料里看到时填。**没有 DOI 就不填字段**，不要生成形如 `10.1016/j.xxx.2021.01.001` 的猜测值。
- `venue`：写期刊/会议标准缩写或全称，全篇统一一种。
- 找不到卷期页码：留空，`verified` 最高只能是 `metadata`。

## 3. 材料里没有的引用怎么办

按顺序尝试，**不要跳步**：

1. 在材料（PDF 正文、参考文献表、补充材料）里找 → 找到就登台账。
2. 材料参考文献表里有条目但无全文 → `verified:"metadata"`，按条目原样登记（不许美化标题）。
3. 完全没有 → 正文写占位：`[[CITE_NEEDED: 该论断需要 1 篇 S 场景下的实证工作]]`，并写进 `result.json.human_confirmation`（`kind:"citation"`，含论断原文与建议检索词）。
4. 若该论断是本文自己的判断 → 删掉占位，改成「we argue / 我们认为」，并在 `fact_source_map` 标 `author_judgment`。

**绝对禁止**：编造作者名、年份、期刊、DOI、页码；把相近标题的两篇文献合并；把 arXiv 预印本写成正式发表。

## 4. 引用必须挂在论断上（三种挂法）

| 挂法 | 例 | 何时用 |
|-|-|-|
| 论断后紧跟（首选） | 「在线到达使离线最优解不可用 [A2021]。 | 引用直接支持该半句 |
| 主语位（强调该工作做了某事） | 「A2021 用滚动时域把成本控制在 6% 以内。」 | 该工作是代表工作、要展开比较 |
| 并列组（同类工作） | 「这一类方法均假设需求已知 [A2021; B2022; C2023]。」 | 只作类别例证，`metadata` 级即可 |

不合格：「近年来相关研究不断涌现 [A2021; B2022; C2023; D2024]。」——引用挂在时间上，不挂在论断上。

## 5. 格式：三种主流，二选一后全篇统一

**author–year（APA 7 风格）**
- 正文：`(Chen & Wang, 2023)`；叙述式 `Chen and Wang (2023)`；三作者以上 `(Chen et al., 2023)`。
- 文末：`Chen, L., & Wang, H. (2023). Rolling-horizon scheduling under stochastic arrivals. European Journal of Operational Research, 305(2), 441–458. https://doi.org/10.1016/j.ejor.2022.09.014`

**numeric（IEEE）**
- 正文：`[3]`，多篇 `[3], [7]` 或 `[3]–[5]`，按首次出现顺序编号。
- 文末：`[3] L. Chen and H. Wang, "Rolling-horizon scheduling under stochastic arrivals," Eur. J. Oper. Res., vol. 305, no. 2, pp. 441–458, 2023.`

**GB/T 7714-2015（中文期刊/学位论文常用）**
- 正文：顺序编码制 `[3]`，或著者-出版年制 `（陈, 2023）`。
- 期刊：`[3] 陈立, 王浩. 随机到达下的滚动时域调度[J]. 系统工程理论与实践, 2023, 43(5): 1120-1132.`
- 会议：`[4] LI X, ZHANG Y. Title[C]//Proceedings of ... . City: Publisher, 2022: 15-22.`
- 学位论文：`[5] 李某某. 题名[D]. 城市: 学校, 2023.`
- 电子资源：`[6] 作者. 题名[EB/OL]. (2023-05-01)[2024-03-02]. https://...`

格式未知时的默认：中文→GB/T 7714 顺序编码；英文→author–year；并在 `uncertainties` 记一条。

## 6. 覆盖检查（`lint.py` 自动出的四项指标）

| 指标 | 定义 | 合格线 |
|-|-|-|
| `coverage.cited_in_text` | 正文出现的引文键数 | ≥ 台账条目 × 0.7 |
| `coverage.orphans` | 台账里有但正文没引的键 | 列出，逐条决定引/删（不许静默留着） |
| `coverage.unknown` | 正文引了但台账没有的键 | **必须为 0**（ERROR） |
| `coverage.metadata_complete` | 四要素（authors/year/title/venue）齐全的比例 | ≥ 0.8 |
| `coverage.claim_bound` | 引用所在句子含论断的比例（人工抽查 5 句） | ≥ 4/5 |

覆盖面的人为底线（评审最常挑的）：
1. **开山工作**：该问题被提出的那篇，必须在。
2. **代表工作**：每条路线 1–2 篇最常被引的。
3. **近 2 年进展**：至少 2 篇（除非领域停滞，须说明）。
4. **对立结论**：与本文结论相反的工作，必须提并解释差异，不能装作不存在。
5. **本文方法的直接前身**：必须明确区分差异（这是「创新性」的实际落点）。

## 7. 引用密度与节奏

- Introduction：每段 2–5 个引用点，P1 密度最高，P4（我们做了什么）不引。
- Related Work：每 100 词 2–4 个引用点；单句并列引用 ≤4 篇。
- 同一篇文献在正文出现 ≤3 次，且不重复支持同一论断。
- 段落内引用应「前密后疏」：先立路线（引），后做比较（自己的话），末句判词不引。

## 8. 交付时引用部分的三个必查

1. `result.json.citation_summary` 是否与正文实际引文数一致（脚本统计，不手数）。
2. 所有 `unverified` 条目是否都在 `human_confirmation` 里。
3. 参考文献表是否与正文引文**双向一致**（正文有表无 → 补；表有正文无 → 删）。
