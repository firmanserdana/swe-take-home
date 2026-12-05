# AI Use & Override Log, and Next Implementation Steps

## Where AI Was Used — and Where I Overrode It

I used AI coding/planning assistance throughout this take-home to accelerate trap auditing, prototype scaffolding, and test generation. Below are six concrete places where an AI-suggested default looked plausible, failed against [sample_cases.json](../sample_cases.json) or live stress-testing, and was explicitly overridden:

1. **Rebalancing Primary-Part vs. Semantic Weights (`0.65 / 0.35` -> `0.35 / 0.65`)**
   - *Initial AI suggestion:* Weight `primary_parts` at `0.65` with `disjoint_primary_part_penalty = 0.35` and `merge_threshold = 0.62`.
   - *Override:* Testing with stubs switched off exposed that `0.65 > 0.62` made shared part SKUs merge unconditionally regardless of text (merging precautionary contactor swaps into real contactor failures) while blocking renamed SKUs (`VALVEPLATE-CX` vs. `VALVEPLATE-CX-V2`) unless text was nearly identical (`0.97`). Rebalanced to `0.35` part / `0.65` semantic (requiring `sem >= 0.42` for shared parts) and lowered `disjoint_primary_part_penalty` to `0.20`, backed by new regression tests.

2. **Resolving the `C-49301` No-Fault-Found Contradiction**
   - *Initial AI suggestion:* Filter out `NO_FAULT_FOUND` (`C-49301`) in pre-clustering triage while still listing `C-49301` inside the 4-cause probability breakdown.
   - *Override:* Kept `NO_FAULT_FOUND` strictly excluded from canonical mechanical causes and surfaced cold-start/intermittent cues separately as an **Intermittent / NFF Risk** banner so operational non-reproducibility does not distort van-parts probabilities.

3. **Rejecting Single-Blob Indexing on Customer Misreporting (`C-48712`, `C-49002`)**
   - *Initial AI suggestion:* Concatenate `customer_description + technician_notes + resolution_text` into one embedding per historical case.
   - *Override:* Separated intake-observable text (`customer_description`) from post-resolution root cause (`technician_notes` + `resolution_text`) so caller misreporting (*"oil puddle"* in `C-48712`) still matches future misreported calls without leaking technician-only answers.

4. **Rejecting Naive `parts_replaced` Grouping (`C-49203`, `C-49355`, `C-48590`)**
   - *Initial AI suggestion:* Treat every entry in `parts_replaced` uniformly as a root-cause label.
   - *Override:* Tagged part SKUs into `PRIMARY`, `CONSUMABLE`, and `UNIT_SWAP` roles — censoring warranty swaps (`UNIT-CX450`), capping consumables (`REFRIG-R410A` at `+0.08`), and gating merges with a ruled-out component veto (`"Contactor tested OK"` in `C-48590`).

5. **Rejecting Binary Expected Information Gain on MNAR Notes (`C-49590`)**
   - *Initial AI suggestion:* Treat unmentioned attributes as `ABSENT` in EIG question scoring.
   - *Override:* Modeled attributes as 3-valued (`PRESENT`, `ABSENT`, `UNKNOWN`) in [models.py](../src/diagnostic_assist/models.py) because sparse notes (`"Water leaking"` in `C-49590`) are Missing Not At Random; EIG likelihoods condition only on observed mentions until real dispatcher Q&A logs accumulate.

6. **Two-Speed RDS `pgvector` Stack Over OpenSearch + Blocking Turn-1 LLM**
   - *Initial AI suggestion:* Deploy OpenSearch + RDS Postgres and run an LLM synchronously on every live intake turn.
   - *Override:* Chose single-store **AWS RDS PostgreSQL + `pgvector` + FTS/`pg_trgm`** for 100k rows / 500 writes/day (reserving OpenSearch for multi-million scale) and moved the LLM off the Turn-1 critical path to protect the `< 3 s` p95 SLA.

*(Testing also caught `"errore e 20 minuti"` falsely parsing Italian `"e 20"` as `E-20` — fixed in [normalize.py](../src/diagnostic_assist/normalize.py) by disallowing spaces between prefix and digits.)*

---

## What I Would Implement Next

1. **Phase 1 — Replace Stubs & Build Golden Set:** Implement `BedrockCaseExtractor` behind `CaseExtractor` and `CohereMultilingualEmbedder` behind `EmbeddingProvider`; annotate 400 stratified cases across EN/DE/FR/IT + rare types (`CX-300`, `CH-350`), verify $\kappa \ge 0.75$, and tune `PipelineConfig` thresholds via B-cubed F1 on a time-split validation set.
2. **Phase 2 — Live Retrieval & Calibrated Scorer:** Provision PostgreSQL 16 + `pgvector` HNSW + FTS/`pg_trgm` RRF fusion, hierarchical Dirichlet (`type -> family`) posteriors with `Other` mass + temperature scaling, and the `< 50 ms` MNAR-safe EIG question loop.
3. **Phase 3 — Serving API & Ingestion Worker:** Deploy FastAPI on ECS Fargate (`/diagnose`, `/answer`, `/closeout`) plus SQS + Lambda for the ~500 daily closed tickets (with sparse HNSW k-NN graph clustering / `fastcluster` replacing the prototype's $O(N_f^3)$ loop).
4. **Phase 4 — Dispatcher Widget, Technician Close-Out & Pilot:** Build the keyboard-first React panel and 1-tap technician close-out screen, validate `< 3 s` p95 latency and ECE in a 2-week shadow run, then measure First-Time Fix in a controlled pilot.
