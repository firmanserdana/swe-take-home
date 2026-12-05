# 4. Evaluation Strategy & Explicit Cuts

## How We Would Know It Works

Because the historical corpus has zero root-cause labels, evaluation happens in two gates: **label-quality validation** first, then **end-to-end diagnostic prediction** on a time-ordered holdout.

### 1. Ground Truth & Inter-Rater Agreement
- **Stratified Golden Set (400–500 cases):** Sample across `equipment_family`, `language` (EN/DE/FR/IT/mixed), and explicitly oversample sparse `equipment_type`s (`CX-300`, `CH-350`) plus known trap slices (`parts_replaced == []`, `resolution_text IS NULL`, warranty SKUs).
- **Double-annotate 100 cases** with two senior service engineers to measure human agreement ceiling (Cohen's $\kappa$) on both `case_type` and canonical cause assignment.
- **Extraction Gate:** Measure **Cohen's $\kappa$** between LLM-extracted (`case_type`, `confirmed_cause_en`, `ruled_out_components`, and 3-valued `discriminating_attributes`) and human annotations before trusting any downstream diagnostic metric.

### 2. Time-Based Evaluation Split (Never Random)
- Split strictly by `created_at`:
  - **Index / Train (oldest ~75%):** historical cases indexed in `pgvector` + FTS and clustered into canonical causes.
  - **Calibration / Validation (~10%):** tune `merge_threshold`, Dirichlet prior weight $\alpha$, `OTHER` prior $\beta_{\text{other}}$, and temperature scaling.
  - **Held-Out Test (newest ~15%):** simulate real live intake using **only** `equipment_family`, `equipment_type`, and `customer_description` (masking `technician_notes`, `parts_replaced`, and `resolution_text`).
- *Why not random cross-validation?* Cold-morning intermittent faults (`C-49301`) are seasonal, part SKUs supersede over time, and random splits leak future cluster structure backward.

### 3. Baselines & Core Metrics
Every model change must beat three simple baselines:
1. **Equipment-type majority cause**
2. **Equipment-family majority cause**
3. **BM25-only nearest neighbor** (no multilingual embeddings, no part-anchored clustering, no calibration)

| Metric | What It Measures | Slice / Detail |
|---|---|---|
| **Top-1 & Top-3 Cause Accuracy** | Did the true cause appear in the top 1 / top 3 suggestions at intake (turn 0) and after simulated Q&A (turn 2)? | Report **both micro-average and macro-average across `equipment_type`s** so `CX-450` cannot hide failure on `CX-300`. |
| **Brier Score & ECE (Reliability Curve)** | Are predicted probabilities honest? | Evaluated per bin and per volume tier (high-volume vs. sparse types). |
| **Parts-on-Van Recall@K** | Did the suggested van parts list cover the `PRIMARY` parts actually replaced (`parts_replaced`) without stuffing the van? | Reported alongside mean parts count per dispatch (proxy for First-Time Fix vs. carrying cost). |
| **Triage Precision / Recall** | Precision/recall on excluding `NON_TECHNICAL`, `UNIT_SWAP_CENSORED`, `NO_FAULT_FOUND`, and `INCOMPLETE_PROVISIONAL`. | Track false-NFF rate on zero-part fixes (`C-48712`, `C-48590`, `C-48934`). |
| **Online Field KPIs (Shadow -> A/B)** | **First-Time Fix (FTF) rate**, 14-day repeat-visit rate, dispatcher handle time, and technician close-out override rate. | Run 2-week silent shadow mode first to verify `< 3 s` p95 latency and zero UI friction. |

### 4. Stop-and-Rethink Criteria
Halt rollout and redesign if any of these starting operational gates fail *(initial heuristics — Landis–Koch substantial agreement for $\kappa$, 8-point reliability band for ECE — to calibrate against field-ops truck-roll economics on the golden set)*:
- **Extraction $\kappa < 0.75$** on `confirmed_cause_en` or `case_type` (garbage labels invalidate every number downstream).
- **Macro Top-3 accuracy fails to beat BM25-only baseline by $\ge +5$ percentage points** or performs worse than `equipment_type` majority on sparse types.
- **Calibration ECE $> 0.08$** after temperature scaling (dispatchers quickly lose trust in noisy overconfident percentages).
- **Technician close-out override rate $> 35\%$** during shadow/pilot rollout or **> 40% `Customer unsure`** rate on top recommended follow-up questions.

---

## 5. What I Cut (and Why)

| Cut Item | Why It Was Cut Within the 3-Hour / V1 Scope | Revisit Trigger |
|---|---|---|
| **Image / photo & audio diagnostics** | Upload pipelines, vision models, and poor workshop lighting add huge scope while all 22 samples show text + error codes carry the main signal. | After text FTF plateaus on visual-only damage (e.g., scored rods, leaks). |
| **Offline mobile mode for field technicians** | Requires local SQLite/ONNX sync, conflict resolution, and mobile packaging; dispatcher on the phone always has reliable connectivity. | V2 field-tech expansion once basement/tunnel connectivity complaints arise. |
| **Learned ML rankers / gradient-boosted re-rankers** | Without ground-truth close-out labels, training a supervised ranker over weak proxies overfits noise. Calibrated Dirichlet counting comes first. | Once 5,000+ technician close-out confirmations accumulate. |
| **LLM fine-tuning** | Prompted Bedrock extraction + multilingual off-the-shelf embeddings require zero GPU maintenance and adapt cleanly across 4 languages. | Only if extraction $\kappa$ stalls despite prompt/schema iteration. |
| **Exhaustive taxonomy for ultra-rare types** | Hand-curating causes for equipment types with $< 10$ cases has tiny ROI compared to automatic `type -> family` fallback. | Automated via family fallback + technician `"Other"` close-out entry. |
| **Production React UI beyond text sketch** | Visual styling does not test diagnostic reasoning; an inspectable CLI + clean product walkthrough delivers higher signal in 3 hours. | Phase 4 post-API verification. |
| **Automated multi-visit session linking without `asset_id`** | The schema lacks `asset_id` / `serial_number`; heuristic customer-text matching risks falsely merging distinct machines at one large facility. | Request `asset_id` exposure from the upstream FSM database first. |
| **Live LLM calls on Turn-1 critical path** | Hitting external LLM APIs synchronously risks breaching the `3 s` p95 SLA on cold starts/throttling; deterministic hybrid search + optional async LLM handles latency safely. | Only if Bedrock sub-500 ms SLA is guaranteed per region. |
