# nanopub-reader

把一篇论文拆成**一条条能各自判真假的断言**，每条断言绑定**最小充分证据**与**可回到原文的位置**，并导出**机器可读**的纳米出版物结构。

> 一句话：模型负责读懂，脚本负责核对。核对不了的东西写成"未支持"，不写成事实。

## 为什么不是"让模型总结一下"

| | 普通 LLM 阅读 | 本 Skill |
|-|-|-|
| 断言粒度 | 一段话塞进一个字段 | 一句一个谓词，可各自判真假 |
| 证据 | 复述、可能改写 | 逐字切片，`doc.json.pages[p-1].text[start:end] == quote` 恒成立 |
| 位置 | "论文里说" | `p4:c5147-5348` + block + 句 id + bbox（可截图高亮） |
| 溯源 | 通常没有 | 标题/作者/年份/DOI/arXiv/文件 sha256/正文 sha256/方法版本 |
| 编造 | 靠模型自觉 | 引文找不到就是 `EVIDENCE_NOT_FOUND`，不产生 evidence |
| 关系强度 | 关联常被写成因果 | 受控词表 + 强度轴，升级即 `RELATION_UPGRADE` |
| 可复现 | 每次措辞不同 | 同一输入同一 `nanopub_id`；脚本部分完全确定 |

## 60 秒上手

```bash
# 0) 自检：29 项，必须全 PASS
python scripts/np_selfcheck.py

# 1) 只有材料时：生成候选清单（退出码 2 是正常的交接点）
python scripts/np_run.py --pdf paper.pdf --workdir /tmp/w --outdir /tmp/o

# 2) 按候选清单写 claims（见 SKILL.md §4），再跑
python scripts/np_run.py --pdf paper.pdf --claims claims.draft.json \
       --workdir /tmp/w --outdir /tmp/o

# 3) 看结果
python -c "import json;r=json.load(open('/tmp/o/result.json'));print(r['status'],r['summary'])"
```

最小可跑示例（用自带固件，不需要任何 PDF）：`bash examples/run_example.sh`。

## 产出

```
result.json          主交付：status / claims / boundaries / uncertainty / output_contract
nanopubs.jsonld      每条充分支持的断言一个纳米出版物（assertion + provenance + pubinfo）
nanopubs.trig        同上，TriG
claims.csv           扁平表，便于逐行人工复核
figures/claim_support.png     支持度与质量旗标
figures/evidence/*.png        证据片段在原文上的高亮截图
run.log              每步命令、退出码、耗时
```

## 质量门

19 个旗标，error / warn / info 三档，每条都带 `basis`（缺哪些词、覆盖率多少、片段里有哪些数字）。完整表见 `SKILL.md §6`。其中 9 个关键门由 `tests/flawed_claims.json` 里**故意写错**的断言守着，改坏了自检就红。

## 目录

```
SKILL.md                 用法与规则（先读这个）
scripts/                 提取 / 候选 / 绑定 / 质检 / 导出 / 总控 / 自检
vocab/relations.yaml     受控关系词表（含强度轴）
schemas/                 claim / nanopub / result 的 JSON Schema
references/              字段字典、算法与阈值、限制、维护
examples/                可复跑的合成示例与输入字段
tests/                   自检固件
```

## 依赖

Python ≥ 3.9。`pymupdf`（推荐，提供 bbox 与截图）、`matplotlib`（图）；缺失时自动降级，不阻塞主流程。其余只用标准库。

## 许可

MIT。
