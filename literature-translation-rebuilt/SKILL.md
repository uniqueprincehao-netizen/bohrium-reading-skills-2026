---
name: literature-translation
description: 翻译科研论文或指定段落，交付逐段双语、术语及可定位证据。适用于 PDF、论文纯文本、Markdown、JATS XML、含段落的 JSON 和 Word 正文，支持长文分批续译、数字和引文核对。
---

# 文献翻译

1. 阅读 /input/task.md 和 /input/case.json，明确源文件、语向、指定范围和原始 output_contract。运行 `python3 /skills/weekly-skill/scripts/translate.py prepare`。打开 /app/work/batches 中的编号文件。每条记录保留来源、PDF 物理页或段落标识、原文和哈希。扫描页先用环境 OCR 查相应页。逐页核对阅读顺序，公式和图注用页面校正。
2. 只译指定范围时，在 /app/work/scope.json 保存目标 unit_id 数组。把待译批次复制到 /app/work/drafts，使用原有的 translations 数组，为每项填写 target。保留 case_fingerprint、unit_id 和 source_sha256。后续批次可参考 previous_context 续接指代与术语，只填写本批 translations。每译完一批就执行 `python3 /skills/weekly-skill/scripts/translate.py build`，在 /app/output 检查 result.json、bilingual.md、qa.json。单批草稿损坏时，修好该批再运行。运行细节见 [调用与验收](references/workflow.md)。
3. 先核对主语、统计量的归属、比较方向、否定、适用条件和不确定措辞，再检查数字、单位、上下标、图号和引用。术语有既定译法时，把原词与译名写为 /app/work/glossary.json 字符串映射。每项证据在 /app/work/evidence.json 提供 unit_id 和逐字 quote。原文重复出现时加 char_start，字符偏移从 0 起。脚本复核带单位的数值、不等号、图表与公式的类别和编号、显式 LaTeX 公式及引文。逐句核查对象归属、语义限定和脚本未覆盖的单位。
4. 案例专有的答案、参数、图形对照等写入 /app/work/fields.json，字段名和数据类型照原契约。参数须附实际引文，图形须指回具有数据或公式支撑的原图。比赛提供原始材料，按该材料决定是否绘图及绘什么。若材料与任务确实涉及二维卷积尺寸，可参考 [图形验证脚本](scripts/verify_figure.py) 的输入接口。
5. 交付前逐一检查 result.json 的原始 case_id、required 字段及类型，再核对双语稿的页码、段落和完整性。明确说明 OCR 失败、术语歧义和未译范围。时间不足时，保留已译批次和明确的部分完成状态。
