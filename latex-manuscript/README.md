# latex-manuscript — LaTeX 写作与编译 Skill

一个能被 Agent 调用的 Skill：围绕"**编译得通、改得对、交得可用、复现得了**"四个问题，
把 LaTeX 修稿/写作变成一条固定、可验证的闭环，而不是让模型去读几千行日志碰运气。

- 纯标准库 Python（3.8+），无第三方依赖；只用本机已有的 TeX 引擎与 bibtex/biber。
- 所有子命令只输出**一份紧凑 JSON**：一次工具调用就能拿到根因、行号和改法。
- 证据随交付物一起产出：`build_report.md`、`build.log`、`provenance.json`（引擎/发行版/命令/遍数/宏包版本/字体/PDF 哈希）。

## 安装与自检

```bash
# 评测环境会装到 /skills/weekly-skill；手动使用时把目录放到任意 SKILL 路径即可
python3 SKILL_DIR/scripts/selftest.py          # 13 项断言，确认本机工具链可用
python3 SKILL_DIR/scripts/lex.py doctor        # 看有哪些引擎、字体、PDF 读取器
```

## 快速开始

```bash
SK=/skills/weekly-skill
python3 $SK/scripts/lex.py contract /input/case.json        # 必须交付哪些字段
python3 $SK/scripts/lex.py audit   WORK_DIR                  # 不编译的静态检查
python3 $SK/scripts/lex.py build   WORK_DIR                  # 多遍编译 + 日志分诊
python3 $SK/scripts/lex.py result  /input/case.json WORK_DIR --patch patch.json --out OUT/result.json
python3 $SK/scripts/lex.py verify  OUT --case /input/case.json   # 交付闸门，全绿才算完成
```

完整流程、输入输出解释、异常处理见 `SKILL.md`；细节在 `references/`。

## 它解决什么，怎么解决

| 现象（基础 Agent 常见） | 本 Skill 的做法 |
|---|---|
| 读整份 `.log`，卡在第一条报错 | 用 `-file-line-error` 编译并设 `max_print_line`，每条诊断独占一行；解析后只回根因 |
| 一条错误触发一串级联报错，逐条去修 | 级联识别：同行/邻近行的症状、同一字体声明、缺文件之后的报错，都指回根因（`cascade_of`） |
| "PDF 出来了"就算完成 | 成功 = 有 PDF **且** 0 错误 **且** 引用/引文全部解析；另外检查版面溢出与 PDF 文本覆盖 |
| 宽表用 `\resizebox` 缩过去 | `layout.ok=false` 拦截 >5pt 的溢出，并给出不缩放的修法 |
| 内容悄悄损坏（`_` 吞空格、缺字形、子文件没 `\input`） | 从 PDF 抽取文本，与源码正文做滑动窗口比对（中文用 6 字窗口），覆盖率 <0.9 报警 |
| 编译能过但 `\label` 写在 `\caption` 前、图表没被引用、模板必填项空着 | 静态 `audit`：20 余项学术写作与模板合规检查，带 `file:line` |
| 交付物无法复现 | 每次构建写 `provenance.json`；`verify` 要求证据与交付源码同属一次构建 |

## 增益怎么验证（公平对照）

平台用相同的固定案例分别跑"基础 Agent"与"加载本 Skill 的 Agent"。本地可按同一口径做：

1. **两组、同一案例、同一模型**：A 组不给 Skill，B 组加载本 Skill；各跑 3 次取中位数。
2. **统一用 `verify` 打分**，指标为闸门通过数/总数，以及：是否出 PDF、`undefined_ref/cite` 数、
   最大溢出 pt、内容覆盖率、是否交付可编辑源码与 `CHANGES.md`/`result.json`。
3. **成本**：记录模型请求次数与墙钟时间（Skill 的固定流程约 10–15 次请求）。
4. 不自造基线数字；两组结果都如实写入提交说明。

本包作者在 **3 个自建案例**上跑通了闭环（官方固定案例由平台运行，结果以平台记录为准）：

| 自建案例 | 引擎 | 修复前根因 | 修复后 |
|---|---|---|---|
| 英文短稿：未转义 `_`、`d_ij` 双下标、表格里裸 `\mu`、`align` 缺 `\\`、引文未接 `.bib` | pdflatex + bibtex | 7 条报错 → 2 个根因 | clean，3 遍，内容覆盖 1.00 |
| 中文稿：`ctexart` + biblatex，字体不存在，`\keywords` 未定义 | xelatex + biber | 6 条报错 → 2 个根因（其余为同一字体声明的级联） | clean，2 遍，覆盖 1.00 |
| 期刊模板：`elsarticle`，宏包选项冲突、缺 booktabs、缺图、`\label` 在 `\caption` 前、硬编码"Table 1"、缺 `\journal`/`keyword` | pdflatex | 3 个根因 + 8 项静态问题 | clean；表格溢出 41.5pt → 用 tabularx 消除 |

## 适用范围与限制

- 适用：有 TeX 引擎的环境里的论文/报告/学位论文修稿、模板迁移、格式整理、编译排错。
- 不适用/需如实上报：模板 `.cls` 缺失、没有任何 TeX 引擎、必须 `-shell-escape` 的宏包（`minted`、`svg`）。
- `audit` 的规则是启发式：verbatim/listings 已跳过，但嵌套环境可能误报；以 `build` 的真实日志为准。
- PDF 文本抽取依赖 `pdftotext`/PyMuPDF/pypdf 之一；都没有时内容检查标记为不可用，不会假装通过。
- `biber`（Perl）在部分系统上首次运行需 60–90 秒。
- 引文/引用确实缺失时，`verify` 接受"已在 `uncertainties` 中登记"的诚实豁免，此时最终状态必须是 `partial`。

## 文件

```
SKILL.md                    入口：何时用、固定流程、失败处理、禁忌
scripts/lex.py              doctor / scan / audit / build / pdf / contract / result / verify
scripts/selftest.py         自检：在示例上跑通"发现→修复→验证"
references/intake.md        读题：case.json / task.md / 材料清点 / 冲突处理 / 预算
references/build.md         引擎选择、遍数、模板家族与必填项、字体、复现
references/errors.md        按错误类别的修复手册
references/writing.md       公式、表格、浮动体、引用、写作规范
references/output.md        result.json / CHANGES.md / SOURCES.md 与证据目录
references/checklist.md     四问验收清单、失败处理表、循环纪律
examples/minimal/           最小示例：坏稿、期望值、修复脚本、真实输出
```

## 维护

新增报错签名：在 `lex.py` 的 `ERROR_RULES` 追加一条 `(正则, 类别, 原因, 修法)`，并在 `references/errors.md` 补一段；
新增静态检查：在 `audit()` 里 `add(level, check, detail, fix, at)`。
改动后运行 `selftest.py`，全绿再提交。
