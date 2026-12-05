# 2. Design Note — Diagnostic Assist Pipeline

## 1. Hard Parts Found in `sample_cases.json`

Inspecting all 22 sample cases surfaces seven structural traps that dictate the architecture:

| Trap in Corpus | Sample Evidence | Failure if Ignored |
|---|---|---|
| **No labels; `parts_replaced` is a broken proxy** | `C-49203` (`UNIT-CX450` warranty swap without teardown); `C-48590`, `C-48712`, `C-48934` (real zero-part fixes); `C-48801` (temp fix, `resolution_text: null`); `C-49301` (`No fault found`); `C-49118` (billing) | Naive part-grouping invents a fake "unit swap" root cause, drops zero-part fixes, pollutes diagnostics with billing, and turns unconfirmed temp fixes into ground truth. |
| **Negation & ruled-out components** | `C-48590` (*"Contactor tested OK"*), `C-48712` (*"No oil leak found"* / *"No leak"*), `C-49002` (*"Battery itself tested serviceable"*), `C-49040` (*"charging system OK"*) | Bag-of-words or embeddings pull `C-48590` toward contactors; naive NFF rules falsely discard `C-48712`. |
| **Customer misreporting (query–doc asymmetry)** | `C-48712` (customer reports *oil puddle*; actual cause is blocked *condensate drain*); `C-49002` (*battery dead* caused by *alternator*) | Concatenating intake + resolution into one embedding hides `C-48712` when the next caller also reports "oil". |
| **Consumable part collisions** | `C-49355` (`["SCHRADER-SUC", "REFRIG-R410A"]`) | Unweighted part overlap merges every refrigerant leak via `REFRIG-R410A`. |
| **Surface variance & ASCII-folded mixed text** | `E-207` / `E207` / `err 207`; `LP-01`; `hyd. lk @ boom cyl`; DE *Hauptschuetz* / *Pleuellager*, FR *verin*, IT *piastra valvole*; mixed-language tickets | Exact keywords miss cross-lingual/shorthand matches; trusting the single `language` column breaks mixed-language cases. |
| **Same symptom, different severity/part** | Boom leak: `C-48604` (`SEALKIT-BC-120`, 1 drop/min) vs `C-48755` (`CYL-BOOM-120`, continuous under load); Knocking: `C-49402`/`C-49480` (bearing) vs `C-49437` (reed valve + `E-207`); Chiller leak: `C-49511`/`C-49590` (hot pump seal) vs `C-49544` (cold fitting) | Clustering without primary-part disambiguation merges distinct repairs; missing severity/location leaves dispatchers guessing. |
| **Skewed volume, cross-family collision, missing `asset_id`** | `CX-300` (`C-49437`) and `CH-350` (`C-49511`) have 1 case each; `C-49355` mentions *compressor* inside a *Water Chiller*; `C-48801`/`C-49002` imply repeat visits | Unscoped search collides chillers with air compressors; rare types starve without family fallback; repeat visits double-count incidents. |

---

## 2. System Architecture (Offline Induction + Two-Speed Live Path)

To meet **< 3 s p95** at reasonable cost, nearly all heavy NLP runs offline; the live path is deterministic lookup plus optional async refinement.

```
OFFLINE / INCREMENTAL (100k backfill + ~500/day)
  Raw Case -> [1. Normalize] -> [2. Triage] --(non-tech/swap/NFF/temp)--> Quarantined / Audit
                                     | (TECHNICAL_CONFIRMED)
                                     v
                          [3. Bedrock Split Extraction]
                           |-- intake_symptoms + intake_codes -> Intake Vector + FTS
                           |-- confirmed_cause_en + ruled_out + 3-valued attrs
                                     |
                                     v
                          [4. Family-Scoped Part-Anchored Clustering]
                                     |
                                     v
             RDS PostgreSQL 16 (pgvector HNSW + FTS/pg_trgm + Cause/Attr Tables)

LIVE DISPATCHER REQUEST (< 3s p95; turns 2+ < 50ms)
  Intake (family, type, text)
     |-> Fast Path (~250ms p95): Normalize -> Multilingual Embed (intake text)
     |     -> Family-Scoped Hybrid RRF (pgvector + FTS/trigram)
     |     -> Hierarchical Dirichlet Posterior + Calibration + Other Bucket
     |     -> MNAR-Safe Expected Information Gain -> Top 2 Questions
     |-> Optional Async LLM Path (race 1.8s timeout): extracts structured attrs
           from complex free text and silently sharpens turn-1 if within budget.
```

---

## 3. Algorithms & Key Tradeoffs

### Stage 1–2: Deterministic Normalization & 5-Way Triage
Before any LLM call, we fold German digraphs (`ä/ö/ü/ß -> ae/oe/ue/ss`) and strip Romance diacritics (`NFKD`), canonicalize error codes (`E207`, `err 207` -> `E-207`, `LP01` -> `LP-01` while ignoring `1500rpm`, `118C`, `CX-450`, and Romance words like Italian `e 20`), expand field shorthand (`hyd. lk @ boom cyl`, `temp fix` vs `ambient temp`), and tag parts as `PRIMARY`, `CONSUMABLE` (`REFRIG-*`), or `UNIT_SWAP` (`UNIT-*`).

A deterministic classifier assigns `NON_TECHNICAL`, `UNIT_SWAP_CENSORED`, `INCOMPLETE_PROVISIONAL`, `NO_FAULT_FOUND`, or `TECHNICAL_CONFIRMED`. A **physical-repair guard** prevents false NFF drops when a technician negates the customer's hypothesis before fixing another issue (`C-48712`: *"No leak. Blocked condensate drain line, cleared."*). *Cost:* deterministic patterns miss rare phrasing on unseen languages, so borderline cases fall through to LLM extraction verification.

### Stage 3: Split Extraction (`intake` vs. `resolution`)
An LLM (`Bedrock` structured JSON) translates and extracts two deliberately separated views:
- **`intake_symptoms`** solely from `customer_description` (preserving misreported terms like `"oil"` in `C-48712` so future misreported calls still match).
- **`confirmed_cause_en`**, **`ruled_out_components`**, and **3-valued `discriminating_attributes`** (`PRESENT` / `ABSENT` / `UNKNOWN`) solely from `technician_notes` and `resolution_text`.

*Alternative rejected:* Fine-tuning an end-to-end multilingual classifier directly on `parts_replaced`. That bakes in `UNIT-CX450`, drops zero-part fixes, and requires costly re-labelling whenever parts or models change.

### Stage 4: Family-Scoped Part-Anchored Canonicalization
Confirmed cases are partitioned by `equipment_family` (sharing causes across `CH-200`/`CH-350` while blocking chiller/compressor word collisions) and clustered via **average-linkage agglomerative clustering** over pairwise similarity:
- **Ruled-out veto:** similarity = `0` if one case explicitly cleared the other's cause/part (`C-48590` vs `C-48211`, `C-49002` vs `C-49040`).
- **Primary-part anchor + semantics:** when both replace primary parts, `0.65 * IDF_Jaccard(primary) + 0.35 * cosine(embed(cause_en))`; when primary parts are disjoint (`VALVEPLATE-CX` vs `REED-CX`, `SEALKIT-BC-120` vs `CYL-BOOM-120`) or one is a zero-part fix (`C-48590`), subtract a `0.35` penalty. When both are zero-part fixes, rely purely on semantic similarity.
- **Consumable cap:** shared `CONSUMABLE` SKUs contribute at most `+0.08`, never enough to cross the `0.62` merge threshold.

*Alternative rejected:* K-Means (requires specifying $K$ per family) or HDBSCAN (drops rare legitimate faults like `CX-300` `C-49437` as "noise"). *Cost:* $O(N_f^2)$ per family requires blocking by part/nearest-neighbor candidates once a single family exceeds ~15k cases.

### Stage 5: Live Hybrid Retrieval (RRF)
At query time we normalize the dispatcher's text, embed it with the multilingual encoder (`cohere.embed-multilingual-v3`), and query `cases_raw` + `case_extractions` filtered by `equipment_family` using:
1. **`pgvector` HNSW cosine search** on `intake_embedding` (plus a low-weight secondary match against `cause_embedding` only when intake text already names technical terms), top 50.
2. **PostgreSQL FTS (`simple` dictionary on folded text) + `pg_trgm`** for exact error codes (`E-207`, `LP-01`), shorthands, and ASCII-stripped compounds, top 50.
3. **Reciprocal Rank Fusion** ($\sum 1/(60 + r_i)$) keeping the top $K = 40$ confirmed neighbors.

*Alternative rejected:* Pure dense embeddings miss exact numeric codes (`E-207` vs `E-208`); pure BM25 misses cross-lingual symptom descriptions without translation.

### Stage 6: Hierarchical Dirichlet Posteriors & Calibration
Let $w_i$ be the normalized RRF+similarity weight of neighbor $i$ mapped to cause $c$. To handle sparse types (`CX-300`, `CH-350`) while preserving type-specific priors on high-volume types (`CX-450`), we blend **type-level** evidence with a **family-level** Dirichlet prior:

$$P_{\text{raw}}(c \mid x, t) = \frac{S_{t}(c) + \alpha \cdot P_{\text{family}}(c \mid x, f) + \beta_{\text{other}} \cdot \mathbb{I}[c = \text{OTHER}]}{\sum_{c'} S_t(c') + \alpha + \beta_{\text{other}}}$$

where $S_t(c)$ is similarity weight restricted to type $t$, $\alpha$ controls fallback strength (e.g., $\alpha=5$ effective neighbors: invisible when $N_t=500$, dominant when $N_t=1$), and $\beta_{\text{other}}$ reserves mass for unseen faults. Raw scores are calibrated via **temperature scaling** (with isotonic fallback once technician close-out labels accumulate) on a time-split validation set. Separate lightweight logistic scoring on cold/intermittent cues drives the **Intermittent / NFF Risk** banner.

*Alternative rejected:* Unsmoothed k-NN vote ratios (overconfident `100%` on `n=1` rare types; zero mass for novel faults).

### Stage 7: MNAR-Safe Next Question Selection
Historical text is **Missing Not At Random**: `C-49590` says *"Water leaking"*, never mentioning hot vs. cold side, whereas `C-49511`/`C-49544` do. Treating silence as `ABSENT` destroys likelihood ratios. We track **3-valued** counts (`PRESENT`, `ABSENT`, `UNKNOWN`) per `(cause, attribute)` and estimate $P(Q=v \mid c)$ **only over cases where $Q$ was explicitly observed** (with Laplace smoothing toward the family marginal), assuming initial conditional independence across answers. Each turn picks the unanswered question maximizing **expected information gain** $I(C; Q)$ weighted by answerability, then updates posteriors via Bayes' rule in < 5 ms. Once live dispatcher Q&A logs accumulate, conditional tables transition from mined text to true Q&A outcomes.

---

## 4. Core Data Structures (PostgreSQL)

- **`cases_raw`**: `case_id PK, equipment_family, equipment_type, created_at, language, customer_description, technician_notes, parts_replaced TEXT[], resolution_text, source_hash`
- **`case_extractions`**: `case_id PK FK, case_type, normalized_intake_text, intake_error_codes TEXT[], intake_embedding VECTOR(1024), confirmed_cause_en, ruled_out_components TEXT[], primary_parts TEXT[], consumable_parts TEXT[], attributes JSONB, cause_id FK`
- **`canonical_causes`**: `cause_id PK, equipment_family, label, is_active, representative_parts TEXT[], error_codes TEXT[], sample_count_by_type JSONB`
- **`cause_attribute_stats`**: `(cause_id, attribute_key) PK, present_cnt, absent_cnt, unknown_cnt, qa_present_cnt, qa_absent_cnt`
- **`diagnostic_sessions`**: `session_id PK, equipment_type, initial_text, shown_causes JSONB, qa_turns JSONB, dispatched_parts TEXT[], tech_confirmed_cause_id, created_at, closed_at`

Example `case_extractions` record (`C-48590`):
```json
{
  "case_id": "C-48590", "equipment_family": "Air Compressor CX", "equipment_type": "CX-450",
  "case_type": "TECHNICAL_CONFIRMED",
  "intake_symptoms": ["no crank", "dead panel"], "intake_error_codes": [],
  "confirmed_cause_en": "Loose and corroded frame ground strap",
  "ruled_out_components": ["contactor"], "primary_parts": [], "consumable_parts": [],
  "attributes": {"panel_dead": "PRESENT", "error_code_present": "UNKNOWN"},
  "cause_id": "air-compressor-cx::loose-and-corroded-frame-ground-strap"
}
```

---

## 5. Backfill (100k) & Incremental Processing (~500/day)

- **100k Backfill:** Export Postgres dump to S3 JSONL -> run deterministic Python normalization + triage locally/ECS (~2 min) -> submit `TECHNICAL_CONFIRMED` shard (~75–85k cases) to **AWS Bedrock Batch Inference** (50% cheaper than on-demand, ~1–2 hrs) + batch embeddings -> bulk `COPY` into RDS **before** building the HNSW and GIN indexes (~$60–$120 one-time).
- **Daily ~500 cases/day:** Closed-case events enter **SQS** -> **AWS Lambda** runs normalize/triage -> Bedrock Converse extraction + embedding -> assigns to nearest existing `CanonicalCause` in that family if similarity $\ge 0.62$, otherwise inserts a provisional candidate cluster -> upserts Postgres tables and `cause_attribute_stats`.
- **Stability & Drift:** Weekly/monthly offline re-clustering runs only on new clusters + unassigned outliers, preserving existing `cause_id`s via a `cause_aliases` table so technician close-out labels never break historical joins.

---

## 6. Silent Failure Modes & Detection

| Stage | Silent Failure Mode | How We Find Out |
|---|---|---|
| **Triage** | New warranty policy SKU (`SWAP-2027`) creates fake root cause | Weekly alert on new SKUs with high symptom entropy across subsystems. |
| **Normalization** | Error code regex strips real measurement or misses new prefix (`AL-09`) | Canary unit suite + daily top unparsed uppercase-digit token report in logs. |
| **LLM Extraction** | Model update drifts `confirmed_cause_en` or misses negation | Nightly run on 200-case golden set measuring schema failures and $\kappa$ drop > 0.05. |
| **Clustering** | Threshold drift collapses distinct repairs or explodes singletons | Track singleton rate, cluster purity vs. `primary_parts`, and human split/merge audit queue. |
| **Calibration / Sparse** | Probabilities drift overconfident or rare types show noisy spikes | Weekly Brier/ECE dashboard sliced by high- vs. low-volume `equipment_type`. |
| **MNAR IG Engine** | Repeatedly asks unanswerable phone questions (`"check internal resistance"`) | Monitor per-question `Customer unsure` click rate; penalize > 40% skip rate in EIG utility. |
| **Live Latency** | Filtered `pgvector` HNSW degrades on rare families | CloudWatch p95 latency alarm > 2.0 s + partial-index / prefilter fallback metrics. |

---

## 7. AWS Stack, Cost & Where It Starts to Hurt

- **Backend & Storage:** **RDS PostgreSQL 16 (`db.r6g.large` + `pgvector` + `pg_trgm` + FTS)** as the single ACID store (~$180/mo), **ECS Fargate** FastAPI service (2 tasks, ~$70/mo), **SQS + Lambda** (~$5/mo), **S3** (~$5/mo), **Amazon Bedrock** (`Cohere Multilingual Embed v3` + `Claude Haiku`/`Nova Lite`, ~$30–$100/mo at 500 cases/day + live intake embeds). **Total: ~$290–$360/month.**
- **Frontend:** **React + TypeScript** embedded agent-assist widget hosted on **S3 + CloudFront**, keyboard-driven for fast phone entry inside existing CRM/FSM tickets.

**Where each choice starts to hurt:**
1. **`pgvector` HNSW + Postgres FTS:** At ~2–5M rows or high QPS, selective `WHERE equipment_family = ...` filters cause HNSW post-filter under-recall (mitigated via `pgvector` iterative index scans / partitioned tables), and Postgres FTS lacks compound decompounding for heavy German prose (`Hauptschütz` variants). *Migration trigger:* move retrieval to **OpenSearch** (keeping Postgres as source of truth).
2. **React web widget:** Requires live connectivity; unusable for field technicians inside basements/tunnels — driving the future cut of an offline mobile cache.
3. **Bedrock external APIs:** Subject to regional quota throttling and silent provider model deprecations; embedding model changes require re-embedding the 100k corpus.
