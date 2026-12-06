# 1. What the Product Actually Is

## Target Users & Closed-Loop Workflow

**Primary user — the Service Dispatcher (on the phone):**
A customer calls with a broken machine. The dispatcher types on a call-center screen while keeping the customer talking. They do not know every machine's failure taxonomy, and callers often misidentify symptoms (e.g., mistaking chiller condensate for an oil leak in `C-48712`). The dispatcher needs ranked causes in **under 3 seconds**, one or two clear questions to ask live, and a reliable van-parts list plus urgency call before hanging up.

**Secondary user — the Field Technician (mobile view of the same case):**
When dispatched, the technician sees the structured case brief on their phone: raw caller statement, dispatcher Q&A answers, top candidate causes, and loaded parts. **At close-out, the workflow ends with a mandatory 1-tap structured confirmation**: confirm a candidate cause, pick *Zero-part adjustment/cleaning*, *No Fault Found*, or *Other* (short note). That close-out step turns unlabelled free text into supervised labels going forward.

---

## Interface & Session Lifecycle

*(Illustrative UI sketch — hypothetical production counts and percentages, not computed from the 22-case sample.)*

```
+-------------------------------------------------------------------------+
| CASE INTAKE: [Air Compressor CX v] [CX-450 v]                           |
| "no crank, dead panel"                              [Analyze (<3s)]    |
+-------------------------------------------------------------------------+
| [!] Intermittent / NFF Risk: Low (check cold-morning pattern below)     |
| [i] Evidence: CX-450 (n=1,240 illustrative historical cases)            |
+----------------------------------+--------------------------------------+
| RANKED CAUSES (Calibrated)       | NEXT DISCRIMINATING QUESTIONS        |
| 1. Main contactor coil     41%   | Q1 [1/2/3]: Has the battery gone     |
|    Part: CONTACTOR-M1            |    dead repeatedly over recent days? |
| 2. Failed starter battery  26%   |    [Yes, recurring] [No, first time] |
|    Part: BATT-95AH               |    [Customer unsure]                 |
| 3. Loose/corroded ground   16%   |                                      |
|    Part: NONE (clean/retorque)   | Q2 [4/5/6]: Does it fail only on     |
| 4. Alternator not charging 10%   |    cold mornings and clear up later? |
|    Part: ALT-450                 |    [Yes, cold only] [No / Always]    |
| 5. Other / unseen cause     7%   |                                      |
+----------------------------------+--------------------------------------+
| DISPATCH DRAFT: Van Parts = [CONTACTOR-M1, BATT-95AH] | Urgency: HIGH   |
| Tech Note: Verify frame ground strap & battery V before swapping parts. |
+-------------------------------------------------------------------------+
```

Key product behaviors:
1. **Calibrated probabilities always include `Other / unseen cause`**: Votes never sum to 100% across known causes alone. On sparse types (`CX-300`, `CH-350`), a badge explicitly notes when priors borrow from the equipment family.
2. **Operational triage stays separate from mechanical causes**: `NO_FAULT_FOUND` (`C-49301`) is **not** listed as a mechanical root cause — instead, cold-start/intermittent cues trigger an **Intermittent / NFF Risk** banner before rolling a truck.
3. **Zero-part fixes surface explicitly**: Causes like `Loose/corroded frame ground strap` (`C-48590`) or `Clogged intake screen` (`C-48934`) show `Part: NONE (inspection/repair)` so technicians verify them before opening spare-part boxes.
4. **Live updates in `< 50 ms`**: Answering a question triggers no LLM call; posterior math and question re-ranking run deterministically.

---

## Walkthrough of One Sample Case: `C-48590` (`CX-450`, *"no crank, dead panel"*)

Case `C-48590` from [sample_cases.json](../sample_cases.json) illustrates how four competing `CX-450` electrical/no-start causes (`C-48211`/`C-48377` contactor, `C-48590` ground strap, `C-49040` battery, `C-49002` alternator) and the cold-morning NFF pattern (`C-49301`) interact during one live call. *(Percentages below are illustrative of a calibrated full-corpus model.)*

### Step 1 — Initial Intake (`< 3 s`)
- **Dispatcher selects** `Air Compressor CX` / `CX-450` and types the exact call shorthand from `C-48590`: **`"no crank, dead panel"`**.
- **Fast path (`< 300 ms`)** normalizes the input and uses the multilingual intake embedding + hybrid lookup to retrieve similar `Air Compressor CX` cases (matching `"no crank, dead panel"` to `C-48211` / `C-48377` / `C-49040` / `C-48590`).
- **System displays:**
  - `Main contactor coil failure` (`CONTACTOR-M1`) — **41%**
  - `Failed starter battery` (`BATT-95AH`) — **26%**
  - `Loose/corroded frame ground strap` (`No part`) — **16%**
  - `Alternator not charging` (`ALT-450`) — **10%**
  - `Other / unseen cause` — **7%**
- **Top 2 questions suggested:**
  - **Q1:** *"Has the battery been going dead repeatedly over recent days, or did this happen suddenly?"* (tests `C-49002` alternator vs. acute fault)
  - **Q2:** *"Does this happen only on cold mornings and start later?"* (screens `C-49301` intermittent NFF risk)

### Step 2 — Customer Answers Live (`< 50 ms`)
- **Customer responds:** *"First time today, won't crank at all — it's indoors and happens regardless of weather."*
- **Dispatcher clicks:** `Q1 -> No, first time` and `Q2 -> No, constant`.
- **Probabilities update deterministically:**
  - `Main contactor coil failure`: **47%** | `Failed starter battery`: **30%** | `Loose/corroded ground strap`: **18%** | `Alternator`: **2%** | `Other`: **3%**; *NFF Risk* clears to `LOW`.
- **Follow-up question Q3 appears:** *"Does the operator see heavy corrosion or looseness on battery/frame ground cables, or have a voltmeter to read battery voltage?"*

### Step 3 — Dispatch Decision
- Operator cannot measure voltage on site (`Cannot check`). Dispatcher commits **`Urgency: HIGH`** with **`CONTACTOR-M1` + `BATT-95AH`** on the van, plus the pre-swap tech note: *"Inspect frame ground strap and load-test battery before replacing contactor."*

### Step 4 — Real Outcome & Technician Close-Out (`C-48590`)
- On site, the technician checks the contactor (`Contactor tested OK`), finds the frame ground strap loose with heavy corrosion, cleans and retorques it (`parts_replaced: []`), and verifies startup.
- At close-out, the technician taps **`Confirm: Loose/corroded frame ground strap (0 parts used)`** — recording both the true zero-part cause and the ruled-out contactor evidence for future training and calibration.
