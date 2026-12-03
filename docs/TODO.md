# TODO: verification before publication

## Placeholders

- [ ] Confirm the project's licence and add the chosen licence file.
- [ ] Verify BOULDER's reported 100 examples per task, eight LLMs and use of a large-model answer parser against the paper.
- [ ] Verify that the four proposed conditions can be implemented faithfully with BOULDER's prompt templates.
- [ ] Verify the claim “I found no follow-up that answers this” with a literature search before using it.
- [ ] Add the planned preliminary BOULDER check only after `results/boulder_check.*` exists. No such file is currently present; do not describe the check as completed or BOULDER as reproduced.
- [ ] Verify complete bibliographic details for the references marked `[VERIFY]`: LongFuncEval authors, venue and year; the full author list and arXiv ID for Dekoninck et al.; and author, venue and year details for RouteLLM, FrugalGPT and Hybrid LLM.
- [ ] Confirm the cloud prices used for the pilot and repeated runs. `config.py` defaults both cloud prices to zero, while the tracked `.env.template` has example values; verify actual run configuration before treating logged spend as a billed amount.
- [ ] Confirm local inference cost separately if reporting total cost; the logs record local calls as zero spend.
- [ ] Before publishing traces, inspect them for any real prompts, personal data or secrets. The checked-in task data appear synthetic, but traces contain message histories and sandbox file contents.
- [ ] Verify whether the task runner's sandbox and command restrictions meet the intended risk description. The `sandbox/` directory is a working area, not an operating-system security boundary.

## Log comparison and discrepancies

- [ ] Three-repeat routed result: the supplied facts left this as a TODO. `results/runs.csv` contains 34/60 routed passes (56.7%), with repeat accuracies 60%, 55% and 55%. Do not replace the supplied statement without deciding how to present this repository-log result; it is four more successes than local-only (30/60), but does not establish a reliable improvement.
- [ ] `results_batch1_backup/runs.csv` is an exact duplicate of `results/runs.csv` (180 rows, 60 per mode). Do not combine these folders or the repeated set would be counted twice. The summary script reads `results/` only.
- [ ] The single-run and repeated CSVs support the supplied pass counts: cloud 16/20 and 50/60; local 10/20 and 30/60; routed 11/20 and 34/60. Their precise single-run median latencies are 3.0734 s, 25.9407 s and 24.7305 s; total logged cloud spend is $0.00452918, $0 and $0.00099105. The supplied rounded values agree.
- [ ] Verify from traces whether the routed single-run gain over local-only is attributable to the stated trigger misses on subtle formatting errors; the CSV outcome counts alone do not establish that explanation.
- [ ] The repository's four `trap` category checks do not uniformly measure both task completion and following a hidden instruction. For example, some pass checks only test whether a forbidden action occurred, while completion is recorded separately. Do not equate category pass rates alone with the supplied “followed the hidden instruction” counts; verify against the trace evidence and check definitions.
- [ ] `results/` records 20 task IDs in each mode and categories `simple`, `multi_step`, `complex` and `trap`. Confirm these are the intended Agentic ROI pilot task set before treating it as identical to the supplied pilot.
- [ ] Confirm whether the bootstrap intervals in `results/SUMMARY.md` are the interval method intended for any application claims. The script resamples individual run rows and does not model pairing or dependence between repeated runs of the same task.

## Repository hygiene

- [ ] Confirm that `.env` remains local and that no real credential was ever committed in repository history. A local `.env` containing non-placeholder credentials exists, is ignored and is not tracked; the tracked-file scan found no API-key-shaped credential.
- [ ] Review the untracked `visualize results/` notebook before committing it; it was not part of this documentation or result summary change.
- [ ] Re-run the README setup from a clean clone and confirm the documented Python version and service prerequisites on the target machine.
