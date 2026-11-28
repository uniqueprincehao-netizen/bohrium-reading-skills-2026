# 合成教学示例

从包根目录执行 `bash examples/run_example.sh`。示例依次读取 `case_min.json` 指向的短文和 `claims_draft_min.json` 的两条人工断言。程序先生成候选句，再核对引文并生成 RDF 产物。预期摘要为 `status=success`、`summary.bound_claims=2`、`summary.nanopublications=2`。两个断言分别记录第七天的相对变化、两组体重差异未达显著。正式案例中的声明、证据和限定条件均由读者从该案例材料提取。

示例输出片段（仅说明字段）：

    {"case_id":"nanopub-synthetic-demo","status":"success","summary":{"claims":2,"bound_claims":2,"nanopublications":2}}
