# 最小调用示例

> 以下输出为**示例**，由本包自带的 `scripts/selftest.py` 在 TeX Live 2026 / Windows / Python 3.13 上实际运行产生；
  不同环境的路径、行尾与耗时会有差异。

**输入**：`broken.tex`（一份编译不过的短稿，含 3 处缺陷）、`refs.bib`、`case.json`。
**调用**：

```bash
SK=/skills/weekly-skill            # 本 Skill 的安装目录
cp broken.tex main.tex             # 在工作副本中操作
python3 $SK/scripts/lex.py contract case.json     # 列出必须交付的字段
python3 $SK/scripts/lex.py audit  .               # 不编译的静态检查
python3 $SK/scripts/lex.py build  .               # 多遍编译 + 日志分诊
```

**示意输出**（已裁剪，完整字段见 `lex.py` 各子命令）：

`contract case.json`
```
case_id: minimal-example
fields:  status, main_tex, pdf, change_log, uncertainties
```

`audit .` —— 编译前就指出：引用了文献却从未接上参考文献表；第 12 行有未转义的 `_`
```json
{ "ok": false, "counts": {"error": 1, "warn": 1},
  "findings": [
    {"level": "error", "check": "bib_not_connected",
     "fix": "Add \\bibliographystyle{...} + \\bibliography{refs} before \\end{document}"},
    {"level": "warn", "check": "unescaped_special", "at": "main.tex:12",
     "fix": "Escape as \\_ \\# , or wrap in $...$ when it is a subscript/index."} ] }
```

`build .` —— 只给根因和具体改法，级联报错不单独列出
```json
{ "ok": false, "verdict": "errors", "engine": "pdflatex", "error_count": 2,
  "fix_batch": [
    {"id": "E1", "file": "main.tex", "line": 12, "class": "math_mode",
     "advice": ["Replace the bare _: use \\_ in text, or $..._{...}$ when it is a subscript."]} ],
  "layout": {"max_overflow_pt": 0.0, "ok": true},
  "next": "Fix the 1 root error(s) in fix_batch together, then rerun build." }
```

同一份原始日志里 TeX 报了 2 条错误；`build` 把第 13 行的 `\end{document} invalid in math mode` 识别为第 12 行的级联，
并从源码行推出"把 `_` 写成 `\_`"。内容检查此时给出覆盖率 0.90（`n_items equal` 中的下标吞掉了空格）。

**修复后**（按 `fix.py` 中的两处编辑）再跑 `build .`：
```
verdict: clean · passes: 3 · bibtex rc: 0 · undefined_cite: [] · content coverage: 1.00
```

**一键复现全部断言**：

```bash
python3 $SK/scripts/selftest.py            # 13 项断言，约 10–60 秒
python3 $SK/scripts/selftest.py --no-tex   # 没装 TeX 时只跑静态检查（4 项）
```
