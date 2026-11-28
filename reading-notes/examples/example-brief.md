## DOC
run: 61c797bf63c6
title: Sparse Attention for Long Document Classification
pages: 1  lang: en  backend: plaintext(no_typography)  structure: numbered
body_font: 0.0  sections: 5

## OUTLINE
S0 | Abstract | p.1-1 | role=abstract | medium
S1 | Introduction | p.1-1 | role=introduction | high
S2 | Method | p.1-1 | role=method | high
S3 | Results | p.1-1 | role=results | high
S4 | Conclusion | p.1-1 | role=conclusion | high

## UNITS  (格式 ID|p页码|句子；引用时只写 ID)

### S0 Abstract | p.1-1 | role=abstract | hints=research_question,method,key_findings
S0#1|p1| We test whether sparse attention matches dense attention on long document classification.
S0#2|p1| Our method keeps one global token and a local window of 64 tokens, reducing memory from quadratic to linear in sequence length.
S0#3|p1| On three benchmarks the sparse model reaches 94.1 percent accuracy while using 38 percent less memory.

### S1 Introduction | p.1-1 | role=introduction | hints=research_question,gap,contribution
S1#1|p1| Long documents can exceed tens of thousands of tokens, and standard self-attention costs memory quadratic in sequence length.
S1#2|p1| Existing sparse methods are mostly validated on generation tasks, so their accuracy loss on classification remains unclear.

### S2 Method | p.1-1 | role=method | hints=data,method,preconditions
S2#1|p1| The model stacks four sparse attention blocks with hidden size 256, a local window of 64 and one learnable global token.
S2#2|p1| We train with Adam at a learning rate of 3e-4 for 10 epochs.

### S3 Results | p.1-1 | role=results | hints=key_findings,effect_size
S3#1|p1| On THUCNews, IMDB and arXiv the sparse model averages 94.1 percent accuracy, 0.3 points below the dense baseline, while memory drops to 62 percent of that baseline.

### S4 Conclusion | p.1-1 | role=conclusion | hints=conclusions,limitations,future_work
S4#1|p1| Sparse attention can approach dense accuracy on long document classification at a much smaller memory cost.
S4#2|p1| We did not evaluate inputs longer than 32 thousand tokens.