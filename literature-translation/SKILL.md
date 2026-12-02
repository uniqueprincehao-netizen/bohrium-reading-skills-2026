---
name: literature-translation
description: 将科研论文或指定章节译成可回查的逐段双语稿，统一术语并核验数字、单位、限定词和引用。适用于整篇翻译、范围翻译和带证据的阅读问答。
---

# 文献翻译

先读 `/input/task.md` 和 `/input/case.json`，确认目标语言、范围、材料清单，以及结果 JSON 的必填字段。译者负责理解和翻译，脚本负责分段、原文定位、术语索引和输出装配。

## 准备原文

在平台运行 `python3 /skills/weekly-skill/scripts/packet.py prepare`。本地可通过 `--input`、`--work`、`--output` 指定目录，每个新案例使用独立工作目录。若只需部分页面或章节，传入 `--pages 2-5` 或重复使用 `--section`。案例提供的双语术语表可通过 `--glossary` 指定，表头为 source、target，两列用制表符分隔。

对照实际材料检查 `units.preview.md` 的阅读顺序，特别注意双栏、跨页续段、图注和公式。案例 `materials` 里的文件名与实际不符时，`prepare` 会改为扫描输入目录并在 `warnings` 中记 `material_name_mismatch`；看到这条要核对文件名，但不必重跑。扫描件或文字层覆盖不足时，按 `resources/workflow.md` 的 OCR 路径恢复页码和文本，再走其中的分步流程。记录辨认困难的符号和页码。多份材料中有扫描件时，从 meta.json 核对文档号，在新的工作目录运行 prepare 并传入 `--text-override D2=转写稿.md`。每页转写前保留 `<!-- page N -->`。

## 在原文旁填写译文

逐批打开工作目录下 `drafts/B*.json`。在每个 unit 的 `translation` 填译文，可加 `notes`。保留原文、段号和批次指纹；它们使载入译文时能够核对来源。用上下文解歧，逐段检查主语、比较方向、置信区间、否定词、公式与文献编号。遇到 cannot exclude，译文须表达“不能排除”；作者保留的不确定性也要保留。术语冲突先查首现定义，再用同一译法覆盖全文。术语质量规则见 `resources/style_guide.md`。

## 长文分批交付

每完成一批草稿，就运行 `python3 /skills/weekly-skill/scripts/packet.py deliver --checkpoint`。读取 `/app/output/result.json` 确认译文数量、状态和缺口，再继续下一批。草稿截断、缺失或段号不一致时，程序仍会导出其他有效批次，并在 `uncertainty` 标出受影响的批次。修复草稿后继续，临近时限时保留最近一次真实阶段成果。批次指纹和原文不一致的译文须回查，源材料变动后应使用新的工作目录准备。

熟悉 JSONL 的使用者也可选择 `deliver --replies /app/work/replies.jsonl`，每行填写 batch_sha256、unit_id、translation，可加 notes。该入口对全部批次做严格检查。引用与数值核对仍以原文为准。

## 生成并复核交付物

运行 `python3 /skills/weekly-skill/scripts/packet.py deliver`。查看输出目录的 `result.json`、`bilingual.md`、`qa_report.md`，在草稿中修订有问题的段落后重新运行 deliver。逐条核对缺段、引文、数字及单位；数值都出现的段落，也要核对每个数值归属的组别。保留页码或段落锚点，未译内容和材料缺口在结果中说明。

题目附有问题时按 `resources/output_contract.md` 整理答案与证据，通过 `--answers` 提交答案文件。复核问题是否逐一作答、答案是否由引文支持；脚本核对当前范围内的段号、锚点和逐字引文。没有可核实依据时说明材料边界并标记低置信度。对照案例逐字段检查最终结果。如契约要求特定类型或额外字段，将依据材料填写的值写入 JSON 对象，运行 `packet.py deliver --fields /app/work/case-fields.json`。检查 `contract_gaps` 并修正缺失字段和类型。遇到截断译稿，修复对应草稿后重跑 deliver。手工校订术语表或按标记重译时使用 `scripts/litpipe.py` 的分步接口，命令和文件格式见 `resources/workflow.md`。
