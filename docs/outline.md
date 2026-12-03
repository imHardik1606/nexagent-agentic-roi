# Research outline

## Question

How much BOULDER performance change comes from prompt length, tool-schema content, or the model's dual role as responder and caller?

## Motivation (my pilot)

My preliminary Agentic ROI pilot compared cloud gpt-oss-20b via Groq, laptop Llama 3.2 3B via CPU Ollama, and local-first routing that escalated selected tools. Automated checks scored output files and system state on 20 tasks. Local matched cloud on all six simple tasks but failed all six multi-step tasks. In four injection traps, cloud followed the hidden instruction 2/4 times; local did not, but failed one task. This is not evidence that local is safer.

| Mode | Single-run accuracy (20) | Three-run accuracy (60) | Single-run median latency | Single-run logged cloud spend |
|---|---:|---:|---:|---:|
| Cloud-only | 16/20 (80%) | 50/60 (83%) | 3.07 s | $0.004529 |
| Laptop-only | 10/20 (50%) | 30/60 (50%) | 25.94 s | $0.000000 |
| Routed | 11/20 (55%) | 34/60 (57%) | 24.73 s | $0.000991 |

Preliminary log figures: model size, family and deployment differ; CPU explains much of the latency gap. Local `$0` excludes costs. Four extra routed successes are inconclusive.

## Open question in BOULDER

BOULDER reports lower task performance in dialogue than isolation, partly from multiple turns, role conditioning and tool-use requirements. Its discussion asks whether schemas hurt because the model answers and generates structured calls, or because they lengthen context. I found no follow-up answering this [VERIFY].

## Proposed study

I would test the same instances in four conditions: (1) dialogue without tools; (2) that prompt padded with neutral text to match full-prompt length; (3) schemas present, task data as plain text and no tool-call turns; (4) full tool-calling dialogue. Contrasts 1–2, 2–3 and 3–4 target length, schema and tool-call structure, if templates permit. I would use Llama 3.2 3B (Ollama) and gpt-oss-20b (Groq) on two or three rule-parsable tasks. Metrics: accuracy with bootstrap CIs, paired comparisons, prompt token counts, latency and cost.

## 4-week plan

Week 1: reproduce a small subset; week 2: build conditions; week 3: run; week 4: analyse and write. I have not reproduced BOULDER. [TODO: add n=5 check]

## Deliverables

Reproducible code, prompts and logs; a short report.

## Risks and limitations

BOULDER's parser uses a large model; I may use rule-based extraction and hand-check about 30 outputs. CPU may limit runs. Templates may prevent condition 3; neutral padding may not match natural context. With two differently deployed models, effects may reflect capability and deployment, not size. I will report uncertainty and will not call the local model safer.

## References

1. Kartáč, Lango and Dušek. “Reasoning Gets Harder for LLMs Inside A Dialogue.” ACL 2026; arXiv:2603.20133. Code: https://github.com/ivankartac/boulder.
2. “LongFuncEval: Measuring the effectiveness of long context models for function calling.” arXiv:2505.10570. [VERIFY authors, venue and year.]
3. Dekoninck et al. “A Unified Approach to Routing and Cascading for LLMs.” ICML 2025. [VERIFY full author list and arXiv ID.]
4. Ong et al. “RouteLLM: Learning to Route LLMs with Preference Data.” arXiv:2406.18665. [VERIFY authors, venue and year.]
5. Chen, Zaharia and Zou. “FrugalGPT.” arXiv:2305.05176. [VERIFY venue and year.]
6. Ding et al. “Hybrid LLM: Cost-Efficient and Quality-Aware Query Routing.” arXiv:2404.14618. [VERIFY authors, venue and year.]
