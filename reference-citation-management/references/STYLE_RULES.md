# 引用规范与字段映射

实现位于 `scripts/ck_core.py`（`fmt_gb7714` / `fmt_apa` / `fmt_ieee` / `fmt_mla` /
`fmt_chicago` / `to_bibtex` / `to_ris` / `to_enw`）。规范名可写
`GB/T 7714-2015`、`GB7714`、`国标`、`APA 7`、`IEEE`、`MLA 9`、`Chicago`，大小写与空格不敏感。

## 1. 文献类型与标识代码

| 内部类型 | GB/T 7714 代码 | 常见来源写法 |
|-|-|-|
| journal | `[J]` | article, JOUR, 期刊论文 |
| book | `[M]` | book, BOOK, 专著 |
| chapter | `[M]//`（析出） | incollection, CHAP, 章节 |
| conference | `[C]//` | inproceedings, CONF, 会议论文 |
| thesis | `[D]` | phdthesis, THES, 学位论文 |
| report | `[R]` | techreport, RPRT, 报告 |
| standard | `[S]` | standard, 标准 |
| patent | `[P]` | patent, 专利 |
| newspaper | `[N]` | newspaper, 报纸 |
| web / preprint | `[EB/OL]` | online, ELEC, arXiv |
| other | `[Z]` | misc, GEN |

缺 `type` 时的推断顺序：来源含 arXiv/bioRxiv/SSRN/预印本 → preprint；
含 Proc./Proceedings/Conference/会议 → conference；含 学报/期刊/Journal/Transactions → journal；
有刊名且（有卷号或页码或 DOI）→ journal；否则 other。

## 2. GB/T 7714—2015（顺序编码制）

```
[序号] 主要责任者. 题名[文献类型标志]. 刊名, 年, 卷(期): 起页-止页. DOI: 10.xxxx/yyyy.
```

要点：

- 著者最多列 3 位，其后加「, 等」或「, et al」；英文姓氏全大写、名用首字母不加点：
  `LIU Y, WANG H`；中文姓名连写：`李明, 王强`。
- 题名后**直接**接类型标志，中间不加句点：`城市轨道交通网络韧性测度方法[J].`。
- 类型标志之后用一个句点＋空格再接出版信息：`[J]. 交通运输工程学报, 2021, 21(3): 45-56.`。
- 专著：`书名[M]. 2版. 北京: 科学出版社, 2020: 45-67.`（英文版次写 `2nd ed.`）
- 析出：`章节题名[M]//专著责任者. 专著题名. 出版地: 出版者, 年: 起页-止页.`
- 会议：`论文题名[C]//论文集名. 出版地: 出版者, 年: 起页-止页.`
- 学位：`题名[D]. 保存地: 保存单位, 年.`
- 电子资源：`题名[EB/OL]. (更新日期). URL.`
- DOI 统一附在条目末尾：`DOI: 10.1016/j.tra.2022.01.007.`
- 正文标注：`[1]`、`[1,3]`、`[1-3]`；连续 ≥ 3 个折叠为区间。

著者-出版年制正文标注：`（李明，2021）`、`（张华，2020；LIU et al.，2022）`，
文末按姓氏字母/拼音排序，不编号。

## 3. APA 7

```
Smith, J. A., & Lee, K. (2020). Title of article. Journal Name, 12(3), 45–67. https://doi.org/10.xxxx
```

- 作者：`Family, F. M.`，最后一位前加 `&`；≤ 20 位全列，超过列前 19 位 + `…` + 末位。
- 年份在括号内，括号后句点；无年份写 `(n.d.)`。
- 期刊名与卷号斜体（纯文本输出不体现），期号在括号内，页码用 en dash `–`。
- 专著：`Author, A. A. (2020). Book title (2nd ed.). Publisher.`
- 章节：`Author, A. A. (2020). Chapter title. In E. Editor (Ed.), Book title (pp. 45–67). Publisher.`
- DOI 以 `https://doi.org/` 形式给出，末尾不加句点。

## 4. IEEE

```
[1] J. A. Smith and K. Lee, "Title of article," Journal Name, vol. 12, no. 3, pp. 45–67, 2020, doi: 10.xxxx.
```

- 作者名首字母在前；两位用 `and`，三位以上逗号分隔、末位前 `and`。
- 题名用双引号，期刊名不加引号；卷 `vol.`、期 `no.`、页 `pp.`。
- 会议：`in Proceedings of …`；专著：`Place: Publisher, Year`。

## 5. MLA 9 / Chicago

- MLA：`Smith, John A., and Kim Lee. "Title." Journal, vol. 12, no. 3, 2020, pp. 45-67.`
- Chicago（著者-年代）：`Smith, John A., and Kim Lee. 2020. "Title." Journal 12 (3): 45–67.`

## 6. 导出格式

| 格式 | 关键字段 | 说明 |
|-|-|-|
| BibTeX | `author/title/journal|booktitle/year/volume/number/pages/doi` | 类型 article/inproceedings/book/incollection/phdthesis/techreport/online/unpublished；页码 `--` |
| RIS | `TY/AU/TI/JO/PY/VL/IS/SP/EP/DO/ER` | 每条以 `ER  - ` 结束 |
| EndNote | `%0/%A/%T/%J/%D/%V/%N/%P/%R/%U` | 记录间空行分隔 |

Citekey 生成：`姓氏+年份`（英文再取题名首词前 5 字母），冲突时追加 `a/b/c`。
中文姓氏保留汉字（biblatex/XeLaTeX 可正常处理）。

## 7. 字段补齐与不补齐

补齐（来自合并且同源的记录）：卷、期、页、DOI、出版者、出版地、版次、摘要、关键词。
不补齐（不得推断）：作者、年份、题名、刊名。缺失即留空，并在 `verification` 记
`missing_author` / `missing_year` / `missing_container`，不写 `[待补]` 占位符污染成品。
