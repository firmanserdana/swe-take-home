# 2. Design Note — Diagnostic Assist Pipeline

## 1. Hard Parts Found in `sample_cases.json`

| Trap in Corpus | Sample Evidence | Failure if Ignored |
|---|---|---|
| **No labels; `parts_replaced` is a broken proxy** | `C-49203` (`UNIT-CX450` warranty swap without teardown); `C-48590`, `C-48712`, `C-48934` (zero-part fixes); `C-48801` (temp fix, `resolution_text: null`); `C-49301` (`No fault found`); `C-49118` (billing) | Naive part-grouping invents fake "unit swap" causes, drops zero-part repairs, pollutes diagnostics with billing, and turns unfinished temp fixes into ground truth. |
| **Negation & ruled-out components** | `C-48590` (*"Contactor tested OK"*), `C-48712` (*"No oil leak found"* / *"No leak"*), `C-49002` (*"Battery itself tested serviceable"*), `C-49040` (*"charging system OK"*) | Embeddings pull `C-48590` toward contactors; naive NFF rules falsely discard `C-48712`. |
| **Customer misreporting (query–doc asymmetry)** | `C-48712` (customer reports *oil puddle*; cause is *blocked drain*); `C-49002` (*battery dead* caused by *alternator*) | Indexing one combined blob hides `C-48712` when the next caller also reports "oil". |
| **Consumable part collisions** | `C-49355` (`["SCHRADER-SUC", "REFRIG-R410A"]`) | Unweighted part overlap merges unrelated refrigerant leaks via `REFRIG-R410A`. |
| **Surface variance & ASCII-folded mixed text** | `E-207` / `E207` / `err 207`; `LP-01`; `hyd. lk @ boom cyl`; DE *Hauptschuetz* / *Pleuellager*, FR *verin*, IT *piastra valvole* | Exact keywords miss variants; trusting the single `language` tag breaks mixed-language tickets. |
| **Same symptom, different severity/part** | Boom leak: `C-48604` (`SEALKIT-BC-120`, 1 drop/min) vs `C-48755` (`CYL-BOOM-120`, continuous); Knocking: `C-49402`/`C-49480` (bearing) vs `C-49437` (reed + `E-207`); Chiller leak: `C-49511`/`C-49590` (hot pump seal) vs `C-49544` (cold fitting) | Unanchored clustering merges distinct repairs; missing severity/location leaves dispatchers guessing. |
| **Skewed volume, cross-family collision, no `asset_id`** | `CX-300` (`C-49437`) and `CH-350` (`C-49511`) have 1 case each; `C-49355` mentions *compressor* inside a *Water Chiller*; `C-48801`/`C-49002` imply repeat visits | Unscoped search collides chillers with air compressors; rare types starve without family fallback; repeat visits double-count incidents. |

---

## 2. System Architecture (Offline Induction + Two-Speed Live Path)

To meet **< 3 s p95** at low cost, extraction and clustering run offline; live requests use deterministic lookup plus optional async LLM refinement.

```
OFFLINE / INCREMENTAL (100k backfill + ~500/day)
  Raw Case -> [1. Normalize] -> [2. Triage] --(non-tech/swap/NFF/temp)--> Quarantine / Audit
                                     | (TECHNICAL_CONFIRMED)
                                     v
                          [3. Bedrock Split Extraction]
                           |-- intake_symptoms + intake_codes -> Intake Vector + FTS
                           |-- confirmed_cause_en + ruled_out + 3-valued attrs
                                     |
                                     v
                          [4. Family-Scoped Part-Anchored Canonicalization]
                                     |
                                     v
             RDS PostgreSQL 16 (pgvector HNSW + FTS/pg_trgm + Cause/Attr Tables)

LIVE DISPATCHER REQUEST (< 3s p95; turns 2+ < 50ms)
  Intake (family, type, text)
     |-> Fast Path (~250ms p95): Normalize -> Multilingual Embed (intake text)
     |     -> Family-Scoped Hybrid RRF (pgvector + FTS/trigram)
     |     -> Hierarchical Dirichlet Posterior + Calibration + Other Bucket
     |     -> MNAR-Safe Expected Information Gain -> Top 2 Questions
     |-> Optional Async LLM Path (1.8s timeout): parses complex free text
           and refines turn-1 scores without ever blocking the 3s SLA.
```

---

## 3. Algorithms & Tradeoffs

- **Normalization & 5-Way Triage:** Fold German digraphs (`ä/ö/ü/ß -> ae/oe/ue/ss`) and Romance diacritics (`NFKD`), normalize error codes (`E207`/`err 207 -> E-207`, `LP01 -> LP-01`, skipping `1500rpm`/`CX-450`/Italian `e 20`), expand shorthand (`hyd. lk @ boom cyl`, `temp fix` vs `ambient temp`), and tag parts (`PRIMARY`, `CONSUMABLE`, `UNIT_SWAP`). Deterministic rules separate `NON_TECHNICAL`, `UNIT_SWAP_CENSORED`, `INCOMPLETE_PROVISIONAL`, `NO_FAULT_FOUND`, and `TECHNICAL_CONFIRMED`, with a physical-repair guard protecting zero-part fixes (`C-48712`: *"No leak. Blocked condensate drain line, cleared."*). *Known gap:* billing/swap/provisional regexes are English-focused (NFF covers EN/DE/FR/IT); Bedrock handles multilingual triage in production.

- **Split LLM Extraction:** Bedrock emits strict JSON separating `intake_symptoms` (`customer_description` only — keeping caller misnomers like `"oil"` in `C-48712`) from `confirmed_cause_en`, `ruled_out_components`, and 3-valued `discriminating_attributes` (`PRESENT`/`ABSENT`/`UNKNOWN`) from `technician_notes` + `resolution_text`. *Alternative rejected:* classifying `parts_replaced` directly bakes in warranty swaps and drops zero-part fixes.

- **Family-Scoped Part-Anchored Canonicalization:** Confirmed cases cluster within `equipment_family` (sharing across `CH-200`/`CH-350`, blocking chiller/compressor collisions). Pairwise similarity applies a ruled-out veto (`0` if cleared), weights primary-part pairs as `0.35 * IDF_Jaccard + 0.65 * semantic_cos` (requiring `semantic_cos >= 0.42` at threshold `0.62` so precautionary swaps don't blindly merge), subtracts `0.20` for disjoint/mixed primary parts (allowing `VALVEPLATE-CX-V2` merges at `>= 0.82` while separating `SEALKIT-BC-120` vs `CYL-BOOM-120`), and caps consumables (`REFRIG-R410A`) at `+0.08`. *Complexity & tuning:* prototype runs $O(N_f^3)$ average-linkage over an $O(N_f^2)$ pair table using weights overfit to the 22 samples; production builds a `pgvector` HNSW k-NN graph clustered with Leiden or `fastcluster` and tunes thresholds via B-cubed F1 on a time-split validation set. *Alternative rejected:* HDBSCAN drops valid rare singletons (`CX-300` `C-49437`).

- **Live Hybrid Retrieval (RRF):** Embed normalized intake text (`cohere.embed-multilingual-v3`), filter by `equipment_family`, and fuse top-50 `pgvector` HNSW (`intake_embedding`) + top-50 Postgres FTS/`pg_trgm` via Reciprocal Rank Fusion ($K=40$). *Alternative rejected:* dense-only confuses `E-207`/`E-208`; BM25-only misses cross-lingual calls.

- **Hierarchical Dirichlet Posteriors & Calibration:** Blend type-level weights $S_t(c)$ with a family prior ($\alpha \approx 5$ effective neighbors, plus `OTHER` mass $\beta_{\text{other}}$), temperature-scaled on a time-split validation set. Cold/intermittent cues drive a separate **Intermittent / NFF Risk** banner.

- **MNAR-Safe Expected Information Gain:** Because unmentioned attributes (`C-49590` omits hot/cold side) are Missing Not At Random, attributes stay 3-valued. $P(Q=v \mid c)$ is estimated only over observed mentions (Laplace-smoothed toward family marginals) and weighted by answerability, picking the top 2 questions maximizing $I(C; Q)$ and updating posteriors in `< 5 ms` until live Q&A logs replace mined counts.

---

## 4. Core Data Structures (PostgreSQL)

- `cases_raw`: `(case_id PK, equipment_family, equipment_type, created_at, language, customer_description, technician_notes, parts_replaced TEXT[], resolution_text)`
- `case_extractions`: `(case_id PK FK, case_type, normalized_intake_text, intake_error_codes TEXT[], intake_embedding VECTOR(1024), confirmed_cause_en, ruled_out_components TEXT[], primary_parts TEXT[], consumable_parts TEXT[], attributes JSONB, cause_id FK)`
- `canonical_causes`: `(cause_id PK, equipment_family, label, is_active, representative_parts TEXT[], error_codes TEXT[], sample_count_by_type JSONB)`
- `cause_attribute_stats`: `((cause_id, attribute_key) PK, present_cnt, absent_cnt, unknown_cnt, qa_present_cnt, qa_absent_cnt)`
- `diagnostic_sessions`: `(session_id PK, equipment_type, initial_text, shown_causes JSONB, qa_turns JSONB, dispatched_parts TEXT[], tech_confirmed_cause_id, closed_at)`

```json
{
  "case_id": "C-48590", "equipment_family": "Air Compressor CX", "equipment_type": "CX-450",
  "case_type": "TECHNICAL_CONFIRMED", "intake_symptoms": ["no crank", "dead panel"],
  "confirmed_cause_en": "Loose and corroded frame ground strap",
  "ruled_out_components": ["contactor"], "primary_parts": [],
  "attributes": {"panel_dead": "PRESENT", "error_code_present": "UNKNOWN"},
  "cause_id": "air-compressor-cx::loose-and-corroded-frame-ground-strap"
}
```

---

## 5. Processing (100k Backfill & ~500/day)

- **100k Backfill:** Export JSONL to S3 -> normalize/triage (~2 min) -> submit ~80k confirmed cases to **Bedrock Batch Inference** + batch embeddings (~$60–$120 one-time) -> `COPY` into RDS before building HNSW/GIN indexes.
- **500/day Incremental:** Closed cases trigger **SQS -> Lambda** (normalize, triage, Bedrock Converse extract/embed, assign nearest family cause if similarity $\ge 0.62$, else provisional cluster) -> Postgres upsert. Monthly re-clustering handles outliers while preserving `cause_id`s via `cause_aliases`.

---

## 6. Silent Failure Modes & Detection

| Stage | Silent Failure Mode | How We Find Out |
|---|---|---|
| **Triage** | New warranty SKU (`SWAP-2027`) creates fake root cause | Weekly alert on new SKUs with high symptom entropy across subsystems. |
| **Normalization** | Error regex strips measurement or misses new prefix (`AL-09`) | Canary suite + daily report of top unparsed uppercase-digit tokens. |
| **LLM Extraction** | Model update drifts `confirmed_cause_en` or drops negation | Nightly 200-case golden-set check alerting on schema errors or $\kappa$ drop > 0.05. |
| **Clustering** | Threshold drift collapses distinct parts or explodes singletons | Track singleton rate, primary-part purity, and human split/merge queue. |
| **Calibration / Sparse** | Rare types turn overconfident or miscalibrated | Weekly Brier/ECE dashboard sliced by high- vs. low-volume `equipment_type`. |
| **MNAR IG Engine** | Suggests unanswerable phone checks (`"check resistance"`) | Track per-question `Customer unsure` rate; penalize > 40% skip rate in EIG. |
| **Live Latency** | Filtered `pgvector` HNSW degrades on rare families | CloudWatch p95 latency alarm > 2.0 s + HNSW iterative-scan metrics. |

---

## 7. AWS Stack, Cost & Where It Starts to Hurt

- **Backend:** **RDS PostgreSQL 16 (`db.r6g.large` + `pgvector` + `pg_trgm` + FTS)** (~$180/mo), **ECS Fargate** FastAPI (2 tasks, ~$70/mo), **SQS + Lambda + S3** (~$10/mo), **Amazon Bedrock** (`Cohere Multilingual Embed v3` + `Claude Haiku`/`Nova Lite`, ~$30–$100/mo). **Total: ~$290–$360/month.**
- **Frontend:** Keyboard-first **React + TypeScript** panel via **S3 + CloudFront** inside the dispatcher ticket screen.

**Where it starts to hurt:** (1) Above ~2–5M rows or heavy QPS, selective `equipment_family` filtering hurts HNSW recall and Postgres FTS lacks German compound decompounding — migrate search to **OpenSearch** keeping RDS as source of truth. (2) React web panel needs connectivity — unsuitable for offline basement/tunnel field work. (3) Bedrock model deprecations require re-embedding the 100k corpus.
