# Sisyphus research record

**Decision: hold automatic adoption.** History changed the chosen search procedure on unfamiliar repositories and improved the best measured candidate under a two-candidate ceiling. Independently timed acquisition experiments found that a fixed strategy completed the tested series sooner. These results justify opt-in investigation and publication of evidence. They do not qualify a universal optimizer.

## Observations

| Study | Fixed comparison | Outcome |
| --- | --- | --- |
| [Lookup](../../benchmarks/sisyphus/lookup.json) | Train on committed Rust files in GModManager, then choose once among scan, cache and index on luau-studio-patch and TheForgeSplitter. | Conventional/project arms scanned. Domain/ecosystem arms indexed. C++ repeated queries took 590.6 ms for conventional and 4.38 ms for ecosystem. HTML took 32.7 and 0.35 ms. All answers matched. About 2.79 s of training was charged separately. The unique-query stress case did not produce a wall-time loss. |
| [Inventory](../../benchmarks/sisyphus/inventory.json) | Train on two repository trees. Compute counts and byte totals by suffix on three other repositories. Charge training to each task. | All 120 checks passed. All 90 project/domain/ecosystem treatments cost more than their paired fixed scan. A single-use case exposed the cost of reusing a broad label. A dissimilar trait caused abstention. Both Evolution contracts returned hold. |
| [One-time acquisition](../../benchmarks/sisyphus/amortized-1.json) | Train once, persist observations and reopen them on eight distinct batches across two held-out repositories. Five arms including always-index. | Across seeds 913–915, ecosystem finished 171–192 ms slower than scan. Always-index finished 60–69 ms faster. None of the learned arms repaid acquisition. The single-query workload exposed negative marginal transfer. [Second run](../../benchmarks/sisyphus/amortized-2.json) · [Third run](../../benchmarks/sisyphus/amortized-3.json) |
| [Bounded calibration](../../benchmarks/sisyphus/calibration.json) | Change one training stage to an evenly spaced sample of up to 32 records. Include DumbMedia as a third holdout, fixed scanning, fixed indexing and native ripgrep invoked per query. Three paired repetitions. | Median totals were 795 ms for full training, 650 ms for sampling, 569 ms for scan and 537 ms for indexing. The sampled arm produced correct answers and missed net crossover in every repetition. Both Evolution modes returned hold. The candidate remains at commit `970a9fb` for replay and was removed from the runtime. |
| [Native campaign replay](../../benchmarks/sisyphus/runtime.json) | Run the actual controller and persisted portfolio on three pinned files, with a fresh database for each arm. All arms pay for a three-candidate Rust campaign, then get two candidates per target. | The conventional arm tested scan and cache. The ecosystem arm tested scan and index in both heldouts. The best C++ candidate took 0.731 ms versus 2.031 ms. On HTML it took 0.207 ms versus 0.821 ms. Both answers passed the fixed line-set check. This was a single developer-run replay. The first foreign project contributed evidence to the second. |

The first study timed the selector plus chosen implementation after acquisition. Its logical units mix postings, probes and line scans and cannot establish throughput. Later studies time acquisition, correctness verification, storage and process startup. The first two amortization runs checked the selector digest after scoring and the candidate tree before scoring. A third attempt correctly stopped when the checkout advanced. The seed-915 replay used a detached checkout of the frozen tree and verified both tree and source before and after. These are application-cold or reused observations; OS caches were uncontrolled. The independent selector studies exercise their own corpus adapters. Only the native replay measures the complete campaign controller.

## What to reuse

The Rust scan performed 98,880 line checks in 46.99 ms, about 2.10 million line checks per second during that candidate. On the single-line HTML input the same kernel checked 48 long lines in 4.02 ms. A line check is therefore a poor cross-project cost unit. The index receipts report posting insertions and map probes separately. The runtime completed one verified batch per candidate, regardless of how many operations it took.

* **Project knowledge** consists of scoped work, timings, failure records and exact acceptance evidence for a pinned corpus.
* **Domain knowledge** can propose a comparison when workload traits and a domain match. The measurements establish coverage for the recorded inputs.
* **Cross-project methodology** belongs in a separate Cortex finding. Charge acquisition once at its real owner, report marginal and cumulative effects, include an always-use-the-best-simple-tool control and attempt an adverse single-use case. The observed failures support these experimental controls.
* **Executable knowledge** currently consists of the bounded lookup portfolio, deterministic ranking and replay commands. No measured benefit qualifies automatic paid inference, generalized code optimization or release promotion. More contextual history can increase cost even when the chosen procedure is correct.

The native receipt provides separate operation counters, checked candidate time, time to first improvement, time to best checked candidate and campaign wall time. These permit per-strategy throughput and gain-per-minute calculations for this replay. Cold learning and previously acquired evidence must be reported separately. Search volume does not count as discoveries. The trials did not meter model tokens, money, external discoveries, avoided model calls, total machine energy, long-term maintenance or stopping accuracy. Their efficiency ratios remain unknown. A ratio with zero inference in the deterministic inner loop has no meaningful per-token denominator. Longitudinal gains require later prospective campaigns and new held-out projects.

## Search methods and selection

The implemented portfolio is deliberately small enough to exhaust. Its selector uses matching workload traits and workload-paired historical relative costs. A bad or unqualified candidate can still be studied against the pinned correctness oracle. Retaining failed evidence and requiring fresh verification are cheaper here than training a surrogate for three choices.

| Candidate approach | Conditions worth testing before adoption |
| --- | --- |
| Greedy hill climbing and beam search | A meaningful neighborhood and low-cost scores. Test plateaus, a deliberately misleading first step and beam-width cost. |
| Simulated annealing and evolutionary search | Rugged objectives, repeatable mutation and a budget for restarts or populations. Compare success probability at equal total evaluations. |
| Bayesian optimization and automated algorithm configuration | Expensive evaluations with predictive features and enough independent instances to train on. Charge surrogate training, uncertainty estimation and cold setup. |
| Successive halving and multi-armed bandits | Cheap partial evaluations predict full results or there are repeated choices with observable rewards. Test early rank reversal before allowing elimination. |
| Monte Carlo tree search | A genuinely branching, sequential decision problem with a trustworthy rollout objective. Three unrelated candidates give little reason to maintain a search tree. |
| Compiler passes and profile-guided optimization | A recurring measured procedure has representative profiles, a deterministic implementation and a correctness check against the unoptimized output. Charge collection and compilation. |
| Meta-learning and warm starts | Similar task features predict useful starting choices on entirely held-out projects. Require a fixed direct strategy and negative transfer controls. |

These are proposed selection conditions, not measured rankings of the listed algorithms. Related primary work includes OpenTuner’s extensible technique portfolio, Hyperband’s resource allocation, UCT’s rollout tree policy, LLVM’s optimization passes and feature-based warm starts in Bayesian optimization. [OpenTuner](https://opentuner.org/tutorial/techniques/) · [Hyperband](https://www.jmlr.org/papers/v18/16-558.html) · [UCT](https://aima.cs.berkeley.edu/~russell/classes/cs294/s11/readings/Kocsis%2BSzepesvari%3A2006.pdf) · [LLVM passes](https://llvm.org/docs/Passes.html) · [Warm starts](https://arxiv.org/abs/1710.06219)

## Reproduction

Use Python, Git and, for the calibration study, ripgrep. Use new output directories for study runs. Check out the original candidate on its own with Git line ending conversion disabled for byte-for-byte verification. Evaluators and receipts in the benchmark directory retain their original bytes. Repository arguments below are local Git roots holding the immutable objects listed in each evaluator.

* For `amortized.py`, use `--selector FROZEN/sisyphus.py` at `2fe23d7`, followed by `--repo` for GModManager, luau-studio-patch and TheForgeSplitter, then `--seed 915 --receipt OUTPUT.json`.
* For `inventory.py`, use the same frozen selector, then five `--repo` arguments for DumbLabs, DumbMCP, DumbIssues, DumbCouncil and luau-studio-patch in that order, followed by `--receipt OUTPUT.json`.
* For `calibration.py`, use `--candidate FROZEN/sisyphus.py` at `970a9fb`, then the three lookup repositories followed by DumbMedia, each with `--repo`, and `--receipt OUTPUT.json`.
* For `runtime.py`, use the current branch and the three lookup repository arguments followed by `--out OUTPUT.json`. Its operator-controlled disposable database grants are limited to the study.
* The first lookup evaluator had machine-specific paths. Its receipt is retained separately. The portable amortization experiment adds a stronger control and acquisition accounting.

Evolution’s preserved packets can be replayed with `python -B evolve.py --db STUDY.sqlite` and the packet on standard input. The trusted release qualifier supports a fixed data-bundle capability list and protects changes outside the bundle. This research branch adds Python and provider code. Qualification needs an independently approved packaging path before shared runtime distribution.
