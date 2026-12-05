# AI Use & Override Log, and Next Implementation Steps

## Where AI Was Used — and Where I Overrode It

I used AI coding/planning assistance throughout this take-home to accelerate data auditing, structural scaffolding, and test generation. Below are five concrete places where an AI-proposed default looked plausible on paper, failed against [sample_cases.json](file:///home/firemini/Documents/gitworks/swe-take-home/sample_cases.json) or the 3-second constraint, and was explicitly overridden:

1. **Resolving the `C-49301` No-Fault-Found Contradiction**
   - *Initial AI suggestion:* Filter out `NO_FAULT_FOUND` cases (`C-49301`) in pre-clustering triage, while also including `C-49301` inside the 4-cause probability list for the `CX-450` won't-start walkthrough.
   - *Override:* Kept `NO_FAULT_FOUND` strictly **excluded** from canonical mechanical causes and modelled it instead as a separate **Intermittent / NFF Risk** banner + triage question. Mixing operational non-reproducibility into mechanical component probabilities distorts van-parts recommendations and calibration.

2. **Rejecting Single-Blob Indexing on Customer Misreporting (`C-48712`, `C-49002`)**
   - *Initial AI suggestion:* Concatenate `customer_description + technician_notes + resolution_text` into one embedding per historical case for retrieval.
   - *Override:* Separated **intake-observable text** (`customer_description`) from **post-resolution root cause** (`technician_notes` + `resolution_text`). In `C-48712`, the customer reports an *"oil puddle"* and the technician writes *"No oil leak found... condensate drain"*; indexing both together lowers similarity when the next customer also calls condensate "oil," and leaks post-visit vocabulary that does not exist during a live phone call.

3. **Rejecting Naive `parts_replaced` Clustering Anchors (`C-49203`, `C-49355`, `C-48590`)**
   - *Initial AI suggestion:* Use shared `parts_replaced` SKUs uniformly as primary clustering anchors and training labels.
   - *Override:* Tagged part SKUs into three explicit roles (`PRIMARY`, `CONSUMABLE`, `UNIT_SWAP`). Whole-unit warranty swaps (`UNIT-CX450` in `C-49203`) are censored; consumables (`REFRIG-R410A` in `C-49355`) are capped at `+0.08` so distinct refrigerant leaks cannot collapse together; and zero-part fixes (`C-48590`, `C-48712`, `C-48934`) cluster purely semantically with a ruled-out component veto so `"Contactor tested OK"` in `C-48590` can never merge into `CONTACTOR-M1`.

4. **Rejecting Naive Binary Expected Information Gain on Sparse Notes (`C-49590`)**
   - *Initial AI suggestion:* Compute Expected Information Gain treating `customer_description` + `technician_notes` as binary presence/absence (unmentioned = `ABSENT`).
   - *Override:* Historical service notes are Missing Not At Random (`C-49590` writes only *"Water leaking"*, omitting hot vs. cold side). Modeled all attributes as 3-valued (`PRESENT`, `ABSENT`, `UNKNOWN`) in [models.py](file:///home/firemini/Documents/gitworks/swe-take-home/src/diagnostic_assist/models.py) and conditioned EIG likelihoods only over observed mentions until live dispatcher Q&A logs accumulate.

5. **Two-Speed Postgres Architecture Over OpenSearch + Synchronous Live LLM**
   - *Initial AI suggestion:* Run OpenSearch + RDS Postgres dual-store and invoke an LLM synchronously on every live intake turn to translate/extract symptoms before querying.
   - *Override:* Chose single-store **AWS RDS PostgreSQL + `pgvector` + FTS/`pg_trgm`** (sized cleanly for 100k rows / 500 writes per day, saving operational complexity and cost) and moved the LLM off the critical path of Turn 1 so deterministic normalization + hybrid lookup meets `< 3 s` p95 reliably, reserving OpenSearch as an explicit scaling migration path.

*(Bonus catch caught during testing: a synthetic Italian test case `"errore e 20 minuti"` initially falsely parsed `"e 20"` as error code `E-20` when keyword regex allowed whitespace between prefix and digits — tightened in [normalize.py](file:///home/firemini/Documents/gitworks/swe-take-home/src/diagnostic_assist/normalize.py) and locked down with a regression test.)*

---

## What I Would Implement Next

1. **Phase 1 — Replace Offline Stubs & Establish Golden Truth**
   - Implement `BedrockCaseExtractor` (Converse API + Batch Inference over S3 JSONL) behind `CaseExtractor` and `CohereMultilingualEmbedder` behind `EmbeddingProvider`.
   - Annotate a stratified 400-case golden set across EN/DE/FR/IT and rare types (`CX-300`, `CH-350`), verify Cohen's $\kappa \ge 0.75$, and tune `PipelineConfig` thresholds via B-cubed F1 on a time-based validation split.

2. **Phase 2 — Live Retrieval & Calibrated Scorer**
   - Stand up PostgreSQL 16 schema with `pgvector` HNSW on `intake_embedding`, `pg_trgm`/FTS (`simple` config on folded text), and RRF fusion.
   - Implement hierarchical Dirichlet (`type -> family`) posterior estimation with `Other / Unseen` mass + temperature scaling, plus the MNAR-safe EIG question selector (`< 50 ms` turn updates).

3. **Phase 3 — Serving API & Ingestion Worker**
   - Package a FastAPI service on ECS Fargate (`/diagnose`, `/answer`, `/closeout`) plus an SQS + Lambda worker running incremental normalization, extraction, and nearest-cause assignment on the ~500 daily closed tickets.

4. **Phase 4 — Dispatcher Widget, Technician Close-Out & Shadow Evaluation**
   - Build the keyboard-first React panel embedded in the dispatcher workflow and the 1-tap technician close-out screen, run 2 weeks in shadow mode checking p95 latency (`< 3 s`) and ECE, then measure First-Time Fix in a controlled pilot.
