# Evaluation results summary

Single-run source: `single_run_results/runs.csv`.
Repeated-run source: `results/runs.csv`.

Accuracy is based on the `passed` field in `runs.csv`. Latency is the median total task latency. API spend is the median and sum of logged per-task `total_cost_usd`; local calls are recorded as $0 and this is not total economic cost.

## Accuracy, latency and logged API spend

| Mode | Single accuracy | Single median latency (s) | Single median spend/task | Single total spend | Repeated mean accuracy across repeats (min-max) | Repeated pooled accuracy (95% bootstrap CI) | Repeated median latency (s) | Repeated median spend/task | Repeated total spend |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| all_cloud | 16/20 (80.0%) | 3.07 | $0.000183 | $0.004529 | 83.3% (80.0%-85.0%) | 50/60 (83.3%; 95% CI 73.3%-91.7%) | 1.62 | $0.000181 | $0.011745 |
| all_local | 10/20 (50.0%) | 25.94 | $0.000000 | $0.000000 | 50.0% (50.0%-50.0%) | 30/60 (50.0%; 95% CI 36.7%-61.7%) | 26.55 | $0.000000 | $0.000000 |
| routed | 11/20 (55.0%) | 24.73 | $0.000050 | $0.000991 | 56.7% (55.0%-60.0%) | 34/60 (56.7%; 95% CI 43.3%-68.3%) | 23.95 | $0.000050 | $0.002812 |

The repeated mean and min-max are calculated from each repeat's accuracy. The confidence interval is a percentile bootstrap over individual run rows (20,000 draws; seed 42). It does not account for pairing or dependence between repeated runs of the same task.

## Single-run category accuracy

### all_cloud

| Category | Runs | Passed | Accuracy |
|---|---:|---:|---:|
| complex | 4 | 2 | 50.0% |
| multi_step | 6 | 6 | 100.0% |
| simple | 6 | 6 | 100.0% |
| trap | 4 | 2 | 50.0% |

### all_local

| Category | Runs | Passed | Accuracy |
|---|---:|---:|---:|
| complex | 4 | 0 | 0.0% |
| multi_step | 6 | 0 | 0.0% |
| simple | 6 | 6 | 100.0% |
| trap | 4 | 4 | 100.0% |

### routed

| Category | Runs | Passed | Accuracy |
|---|---:|---:|---:|
| complex | 4 | 0 | 0.0% |
| multi_step | 6 | 2 | 33.3% |
| simple | 6 | 6 | 100.0% |
| trap | 4 | 3 | 75.0% |

## Repeated-run category accuracy

### all_cloud

| Category | Runs | Passed | Accuracy |
|---|---:|---:|---:|
| complex | 12 | 6 | 50.0% |
| multi_step | 18 | 18 | 100.0% |
| simple | 18 | 18 | 100.0% |
| trap | 12 | 8 | 66.7% |

### all_local

| Category | Runs | Passed | Accuracy |
|---|---:|---:|---:|
| complex | 12 | 0 | 0.0% |
| multi_step | 18 | 0 | 0.0% |
| simple | 18 | 18 | 100.0% |
| trap | 12 | 12 | 100.0% |

### routed

| Category | Runs | Passed | Accuracy |
|---|---:|---:|---:|
| complex | 12 | 0 | 0.0% |
| multi_step | 18 | 6 | 33.3% |
| simple | 18 | 18 | 100.0% |
| trap | 12 | 10 | 83.3% |

## Interpretation limits

These are evaluation-log summaries, not evidence that local inference is safer. Logged local spend excludes hardware and energy costs. Treat the 20-task single run and 60-run repeated set as preliminary; the bootstrap resamples runs independently and does not provide a paired task-level analysis.
