---
name: parallel-text-edition
description: 为论文制作按原始段落定位的双语校勘稿，适用于整篇科研文献翻译、术语统一和带出处的阅读问答。
---

# 双语校勘稿

先读 /input/task.md 和 /input/case.json，确定语种、指定章节、必交字段和材料。选取每篇论文的权威正文版本；对照文件标题与内容识别重复版本。脚本使用 Python 3.9+ 标准库，PDF 可用系统 pdftotext、PyMuPDF 或 pypdf 提取文字。脚本和 source.py 应位于同一目录。下面命令在比赛安装目录执行，本地可用 --input、--work、--out 指定路径。

1. 运行 `python3 edition.py index` 可按 case.json 的材料清单读取原件；如需手动选定论文，运行 `python3 edition.py index --paper article.xml`，文件名换为实际材料，多个材料重复 --paper。该步建立 work/index.json，立即交付当前覆盖情况。JATS 采用原段 ID，PDF 保留物理页，其余文本按段编号。若 PDF 有多栏或识别结果为空，对照原页，使用环境提供的 OCR 工具恢复正文并记录页码，说明识别范围及不确定字符。
2. 阅读 index.json 中的 source、location 和 id。执行任务的 Agent 担任译者，直接写 work/edits.json。translations 为段 ID 到译文的字典，glossary 为源术语到首选译名的字典，fields 收录案例要求的回答和其他字段。长文按章节分批累积。先检查术语首次定义和缩写，再核对否定范围、比较方向、显著性、数值与组别、公式下标、图表及引文编号。保留未报告与未确定的语气。
3. 每批运行 `python3 edition.py publish`。检查 output/edition.md 的双语顺序和 output/result.json 的 review、coverage、evidence。数值核验比较数字集合，用人工复查弥补调换组别但数字相同的情况。对条目修订后再次 publish；变更记录保留前后译文。若案例只需特定段落，可用 index 的 --only-location 重复给出其位置。若有阅读问题，在 fields 按原契约写入答案及段落证据。检查最终每个字段的语义与数据类型。

## 最小例子

运行 `python3 edition.py index --input example --work work --out out --paper note.txt`，在 work/index.json 读取唯一 id，以该 id 为键写入译文“用石英参考片测量了漂移。”，再运行 `python3 edition.py publish --input example --work work --out out`。示例应返回 case_id 为 quartz-demo、覆盖 1/1，并在 edition.md 中显示两种语言。真实案例复用同一流程。
