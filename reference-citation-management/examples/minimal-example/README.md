# 最小调用示例

一组可直接运行的输入、调用方式与示意输出。**下面的输出是示例，不是平台正式案例结果。**

## 输入

`case.json`（2 条文献，其中两条为同一篇的重复著录；稿件 2 句话，1 句为论断句，1 句为自指句）：

```json
{
  "case_id": "minimal-01",
  "manuscript": "# 城市绿地降温效应初探\n\n已有研究表明，城市绿地能显著降低周边地表温度。\n本研究发现，绿地斑块面积每增加10%，降温幅度约为0.3℃。\n",
  "library": [
    {"id": "greenspace-2021", "title": "Cooling effect of urban green space on land surface temperature",
     "authors": ["Chen, Wei", "Zhao, Lin"], "year": 2021,
     "journal": "Urban Forestry & Urban Greening", "volume": "64", "pages": "127-139",
     "doi": "10.1016/j.ufug.2021.127139", "type": "journal"},
    {"id": "dup-of-greenspace-2021", "title": "Cooling effect of urban green space on land surface temperature",
     "authors": ["Chen W", "Zhao L"], "year": 2021, "journal": "Urban Forestry & Urban Greening",
     "volume": "64", "pages": "127-139", "doi": "10.1016/j.ufug.2021.127139", "type": "journal"}
  ],
  "output_contract": {"manuscript_path": "定稿路径", "reference_list": "参考文献表", "status": "状态"}
}
```

## 调用

```bash
python scripts/citekit.py run --input examples/minimal-example/case.json --out /tmp/min-out
```

## 示意输出（示例）

`manuscript_cited.md`：

```markdown
# 城市绿地降温效应初探

已有研究表明，城市绿地能显著降低周边地表温度[1]。本研究发现，绿地斑块面积每增加10%，降温幅度约为0.3℃。

## 参考文献

[1] CHEN W, ZHAO L. Cooling effect of urban green space on land surface temperature[J]. Urban Forestry & Urban Greening, 2021, 64: 127-139. DOI: 10.1016/j.ufug.2021.127139.
```

`result.json` 关键片段（示例）：

```json
{
  "case_id": "minimal-01",
  "status": "complete",
  "summary": "正文新增引用 1 处；参考文献 1 条；去重合并 1 组；存疑/待核 0 条，错误 0 条；缺证据句 0 处。编号连续性：通过。",
  "citation_plan": [
    {"sentence_id": "B02S00", "sentence": "已有研究表明，城市绿地能显著降低周边地表温度。",
     "claim_score": 0.56, "need": "high", "anchor": "sentence_end",
     "inserted": [{"key": "R0001", "score": 0.62, "basis": "主题余弦0.31; 词覆盖0.66"}],
     "status": "inserted"}
  ],
  "dedup": {"before": 2, "after": 1, "merged_pairs": 1},
  "verification": {"counts": {"error": 0, "warn": 0, "info": 0}, "passed": true},
  "contract_echo": {"manuscript_path": {"path": "…/manuscript_cited.md"}, "reference_list": {"…"}, "status": "complete"}
}
```

## 读法

- 第 2 句「本研究发现…」是自指句，论断分被扣至阈值以下，**不会**被硬加引用——这是刻意的。
- 两条库记录 DOI 相同，被合并为 1 条，`dedup.before=2 / after=1`。
- 正文 `[1]` 与文末 `[1]` 由同一次编号分配产生，不存在两套数字。
