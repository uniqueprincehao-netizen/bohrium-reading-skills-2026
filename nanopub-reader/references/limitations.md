# 限制与失败模式 / Limitations

照实写，不修饰。下面每一条都对应一个已知会出问题的地方，以及出问题时产物里会留下什么痕迹。

---

## 1. 会失效的输入

| 输入 | 表现 | 产物里的痕迹 | 应对 |
|-|-|-|-|
| 扫描件（无文本层） | 提取拿到 < 200 字符 | 退出码 3；`text_layer.present=false`；`action` 指向 OCR | 先 OCR 成 .txt 再跑；状态记 partial |
| 文本层稀疏（< 350 字符/页） | 句子残缺、连字符多 | `text_layer.quality=poor|sparse`，`uncertainty` 有提示 | 逐条核验 quote |
| 双栏跨栏阅读顺序错乱 | 句子被拼错 | 章节标签可能错位 | 看 `locator.section` 是否合理 |
| 表格数值以矢量字形绘制 | 抽到 `GGGG...` 一类乱码 | `uncertainty`（quality 下降） | 只定位到 caption，标 `figure_table` |
| 公式/符号为主的段落 | 关系线索识别不到 | `rel_s=0.3`，支持度偏低 | 该条降级为 partially_supports |
| 非编号小标题且无字号差异 | 漏判章节 | `section` 停在上一节 | 已知边界，`uncertainty` 固定提示 |
| 预印本无 DOI/年份 | `PROVENANCE_INCOMPLETE` | 缺哪个字段就报哪个 | 从 case.json 或首页补 |

## 2. 会误判的地方（假阳性）

- **范围误判**：`SCOPE_LOST` 依赖"介词 + 人群/情境名词"的模式。`in the assay` 这类不认识的搭配不会触发；反过来，`for mice` 出现在与断言无关的从句里也会误报。判据写在 `basis.markers_in_evidence`，可人工否决。
- **主体混淆**：按词重合率判定，长主语（"the nanopublication collection described in Section IV"）容易掉到阈值以下。修法是把主语缩短成原文的实体名，而不是关掉检查。
- **过宽判定**：并列句靠标点与线索词识别。`X reduces A and B` 会被抓；`X reduces A as well as B` 因线索词只命中一个可能漏判。
- **数字比对**：只做字面与英文数词匹配，不做单位换算。原文 `1.2 × 10^6` 与断言 `1200000` 视为不一致（会报错，不会静默通过）。
- **重复判定**：只按 (文本, 关系, 条件) 判重。同一事实换个说法不会被判重，需人工合并。

## 3. 不做的事

- 不判真值。原文说错了，本 Skill 忠实转述并给出支持度，不纠正科学结论。
- 不做翻译、不做全文摘要、不做引用网络、不做图表数值复现。
- 不做跨论文合并（nanopub_id 支持跨运行去重，但合并没有实现）。
- 不推断作者意图，不补写原文没有的限定条件。

## 4. 评分口径的自限

`support_score` 是**加权平均**，不是概率。0.90 表示"六项检查里绝大多数通过"，不表示"90% 可能为真"。跨论文比较分数没有意义，只能在同一篇、同一方法版本内比较。

`confidence.level=high` 只说明"这段原文确实这么写、且断言忠实于它"，不说明该结论在领域内成立。

## 5. 已知的工程妥协

- 跨行断词的连字符保留（`an-nounced`），因为无法在不引入词典的前提下区分"真连字符"与"排版断词"。匹配免疫，显示不美观。
- 句子不跨 block。极少数被 PDF 切成两块的句子会得到两个半句，第二个半句可能缺主语 → 表现为 `SUBJECT_CONFUSION`。
- `bbox` 只在 pymupdf 后端存在；其它后端只有字符定位，没有截图。
- TriG 与 JSON-LD 由本仓库手写序列化，未引 rdflib；已通过 `nanopubs.jsonld` 可 `json.load` 与 TriG 结构完整性自检，但未做完整 RDF 规范校验（如 IRI 百分号编码的边角情况）。

## 6. 如果你的用途超出上述边界

明确说"不适用"，不要用本 Skill 的输出假装覆盖了它。`result.json` 的 `boundaries.not_reported` 与 `uncertainty` 就是留给这句话的位置。
