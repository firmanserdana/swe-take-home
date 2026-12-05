# Diagnostic Assist — Take-Home Submission

## Deliverable Guide

| Section | Location | Summary |
|---|---|---|
| **1. Product & Walkthrough** | [docs/01_product.md](docs/01_product.md) | Dispatcher-first phone workflow (`< 3 s` initial load, `< 50 ms` Q&A turns), technician close-out label flywheel, and walkthrough of sample case `C-48590`. |
| **2. Design Note (2–3 pages)** | [docs/02_design_note.md](docs/02_design_note.md) | Corpus trap audit, two-speed architecture, algorithms & tradeoffs, Postgres/`pgvector` schemas, 100k/500-day processing, silent failure detectors, AWS stack & scaling limits. |
| **3. Implemented Component** | [src/diagnostic_assist/](src/diagnostic_assist/) | Pure Python 3.11+ zero-dependency implementation of **Offline Canonical Cause Induction** (`normalize`, `triage`, `extract` protocol + stub, family-scoped `canonicalize`, `pipeline`, `cli`) + 27 unit/e2e tests in [tests/](tests/). |
| **4. Evaluation & What I Cut** | [docs/03_evaluation_and_cuts.md](docs/03_evaluation_and_cuts.md) | Stratified golden set ($\kappa$), time-based split, baselines, macro-type & van-recall metrics, stop-and-rethink criteria, and explicit scope cuts. |
| **5. AI Use & Next Steps** | [docs/04_ai_use_and_next_steps.md](docs/04_ai_use_and_next_steps.md) | Concrete log of AI defaults overridden (including stub-ablation findings), plus a 4-phase implementation roadmap. |

---

## Why Offline Canonical Cause Induction Is the Riskiest Component

I chose to build **turning unlabelled historical closed cases into canonical root causes** because every downstream number in the product — prior probabilities, Dirichlet rare-type fallback, information-gain question ranking, parts-on-van recommendations, and offline evaluation — rests directly on those induced labels. If naive `parts_replaced` clustering turns warranty unit swaps (`C-49203`) into a fake mechanical fault, drops legitimate zero-part repairs (`C-48590`, `C-48934`, `C-48712`), collapses distinct refrigerant leaks via shared consumables (`C-49355`), merges cleared components (`"Contactor tested OK"` in `C-48590`) into wrong causes, or keeps billing/provisional/NFF cases (`C-49118`, `C-48801`, `C-49301`) in the denominator, then the entire system silently computes well-calibrated confidence scores over corrupted labels.

---

## What Actually Drives the Prototype Clusters (and Known Limits)

Be transparent about what the offline stubs do on [sample_cases.json](sample_cases.json):
- **Stubs vs. real NLP:** In this offline prototype, `StubBedrockExtractor` supplies normalized English cause phrasings for the 22 sample IDs, and `StubMultilingualEmbedder` hashes domain concepts plus word/character n-grams. Switching both off splits the DE/IT pairs (`C-48377`, `C-49266`, `C-49480`) into singletons, confirming that cross-lingual clustering in production genuinely depends on Bedrock extraction and dense multilingual embeddings.
- **How parts and semantics interact:** Using `shared_primary_part_weight = 0.35`, `semantic_weight = 0.65`, `disjoint_primary_part_penalty = 0.20`, and `merge_threshold = 0.62`, a shared primary part SKU acts as an anchor rather than an unconditional merge key (`0.35 < 0.62`). Same-part pairs still require semantic agreement (`>= 0.42`) — blocking precautionary swaps when technician notes name another fault — while superseded SKUs (`VALVEPLATE-CX` vs. `VALVEPLATE-CX-V2`) can still merge when cause semantics match closely (`>= 0.82`).
- **Remaining limits:** A vague precautionary-swap note (e.g., `"replaced contactor"` with no underlying root cause recorded) will still fool text-only clustering until technician close-out confirmations replace free-text labels. Likewise, the similarity weights in [config.py](src/diagnostic_assist/config.py) were picked against the 22-case sample and must be re-tuned on a time-split validation set using B-cubed F1.

---

## How to Run Locally

Pure Python 3.11+ standard library only — zero external packages required.

```bash
# Run canonical cause induction across all 22 sample cases
PYTHONPATH=src python3 -m diagnostic_assist.cli sample_cases.json

# Emit structured JSON report
PYTHONPATH=src python3 -m diagnostic_assist.cli sample_cases.json --json

# Run full unit & end-to-end test suite (27 tests covering sample traps + unseen edge cases)
PYTHONPATH=src python3 -m unittest discover -s tests -v
```
