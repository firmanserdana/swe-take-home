# 1. What the Product Actually Is

## Target Users & Closed-Loop Workflow

**Primary user — the Service Dispatcher (on the phone):**
A customer calls with a broken machine. The dispatcher is typing on a call-center screen while keeping the customer talking. They do not know the machine's failure taxonomy, and the customer often misidentifies what they are seeing (e.g., mistaking chiller condensate for an oil leak in `C-48712`). The dispatcher needs an answer in **under 3 seconds**, clear discriminating questions to ask live, and a reliable van-parts list + urgency call before ending the call.

**Secondary user — the Field Technician (mobile view of the same case):**
When dispatched, the technician receives the structured case brief on their phone: the customer's raw statement, any answers gathered by the dispatcher, the top candidate causes, and what tools/parts were loaded. **At job close-out, the workflow ends with a mandatory 1-tap structured confirmation**: confirm one of the candidate causes, pick *Zero-part adjustment/cleaning*, *No Fault Found*, or *Other* (short text). That close-out step turns an unlabelled historical text dump into clean supervised labels from day one.

---

## Interface & Session Lifecycle

```
+-------------------------------------------------------------------------+
| CASE INTAKE: [Air Compressor CX v] [CX-450 v]                           |
| "Unit won't start, panel is completely dead."        [Analyze (<3s)]    |
+-------------------------------------------------------------------------+
| [!] Operational Check: No cold-weather/intermittent flag active         |
| [i] Evidence: CX-450 (n=1,240 historical cases; high confidence)        |
+----------------------------------+--------------------------------------+
| RANKED CAUSES (Calibrated)       | NEXT DISCRIMINATING QUESTIONS (Hot)  |
| 1. Main contactor coil     41%   | Q1 [1/2/3]: Has the battery gone     |
|    Part: CONTACTOR-M1            |    dead repeatedly over recent days? |
| 2. Failed starter battery  26%   |    [Yes, recurring] [No, first time] |
|    Part: BATT-95AH               |    [Customer unsure]                 |
| 3. Loose/corroded ground   16%   |                                      |
|    Part: NONE (clean/retorque)   | Q2 [4/5/6]: Does it fail only on     |
| 4. Alternator not charging 10%   |    cold mornings and start later?    |
|    Part: ALT-450                 |    [Yes, cold only] [No / Always]    |
| 5. Other / unseen cause     7%   |                                      |
+----------------------------------+--------------------------------------+
| DISPATCH DRAFT: Van Parts = [CONTACTOR-M1, BATT-95AH] | Urgency: HIGH   |
| Tech Note: Verify ground strap & battery voltage before swapping parts. |
+-------------------------------------------------------------------------+
```

Key product rules visible in the UI:
1. **Calibrated probabilities always include `Other / unseen cause`**: We never normalize candidate votes to force 100% across known clusters. For sparse equipment types (`CX-300`, `CH-350`), a badge explicitly informs the dispatcher that estimates borrow strength from the equipment family.
2. **Operational triage stays separate from mechanical causes**: `NO_FAULT_FOUND` (`C-49301`) is **not** ranked alongside mechanical defects like a failed contactor — instead, cold-start/intermittent cues raise an **Intermittent / NFF Risk** banner prompting the dispatcher to check reproducibility before rolling a truck.
3. **Zero-part fixes are first-class recommendations**: Causes like `Loose ground strap` (`C-48590`) or `Clogged intake screen` (`C-48934`) surface with `Parts: NONE (inspection/repair)` so technicians check them before replacing expensive assemblies.
4. **Live updates in <50 ms**: Answering a question calls no LLM — it updates posteriors and re-ranks questions deterministically on the client/API in milliseconds.

---

## Step-by-Step Walkthrough: `CX-450` — *"Unit won't start, dead panel"*

This scenario matches the competing failure modes observed in `C-48211`/`C-48377` (contactor), `C-48590` (ground strap), `C-49040` (battery), `C-49002` (alternator), and the cold-start NFF pattern in `C-49301`. *(Illustrative probabilities below reflect a calibrated deployment on the full corpus.)*

### Step 1 — Initial Intake (< 3 s)
- **Dispatcher enters:** Equipment type `CX-450` (`Air Compressor CX`) and types: *"Unit won't start, no lights on control panel."*
- **System shows (in ~250 ms):**
  - **Causes:**
    1. `Main contactor coil failure` (`CONTACTOR-M1`) — **41%**
    2. `Failed starter battery` (`BATT-95AH`) — **26%**
    3. `Loose/corroded frame ground strap` (`No part`) — **16%**
    4. `Alternator not charging` (`ALT-450`) — **10%**
    5. `Other / unseen cause` — **7%**
  - **Top 2 Questions (highest expected information gain across top 4 causes + NFF guard):**
    - **Q1:** *"Has the battery gone dead repeatedly over the last few weeks, or did this happen suddenly for the first time?"* (separates alternator `C-49002` from acute failure)
    - **Q2:** *"Does this only happen on cold mornings and clear up later in the day?"* (screens `C-49301` intermittent NFF risk)

### Step 2 — Customer Answers Live (< 50 ms)
- **Customer says:** *"First time it happened — completely dead when we arrived on site this morning, and it's 18 °C in the workshop, not freezing."*
- **Dispatcher clicks:** `Q1 -> First time` and `Q2 -> No, warm/constant`.
- **Probabilities update immediately:**
  - `Main contactor coil failure`: **47%** (`CONTACTOR-M1`)
  - `Failed starter battery`: **30%** (`BATT-95AH`)
  - `Loose/corroded ground strap`: **18%** (`No part`)
  - `Alternator not charging`: drops to **2%** (not recurring)
  - `Other / unseen cause`: **3%**
  - *NFF Risk banner:* cleared (`LOW`).
- **Next best question appears:**
  - **Q3:** *"If someone on site turns the key or has a multimeter, does the battery measure under 11 V, or does external jump power wake up the display?"*

### Step 3 — Branching on Customer Capability & Dispatch Decision
- **If the customer has no multimeter (common on a busy site):** Dispatcher clicks `Cannot check on site` and commits the dispatch.
  - **Recommended Van Load:** `CONTACTOR-M1` (small, high probability) + `BATT-95AH` (high probability, low return cost), plus inspection note: *"Check frame ground strap tightness/corrosion (`C-48590`) and load-test battery (`C-49040`) before replacing parts."*
  - **Urgency:** `HIGH` (machine hard-down).
- **If the customer says *"Tried jump-starting; panel stayed completely dead"*:** Battery drops to **5%**, pushing `Main contactor` (**64%**) and `Loose ground strap` (**27%**) to the top — saving the technician from hauling a heavy 95 Ah battery unnecessarily.

### Step 4 — Field Technician Close-Out (Completes the Loop)
- Technician arrives, tests the battery (12.6 V), inspects the frame ground strap — finds heavy corrosion, cleans and retorques it (`C-48590` pattern).
- On mobile close-out, the technician taps **`Confirm: Loose/corroded ground strap (0 parts used)`**.
- That single tap records a ground-truth label tied to the dispatcher's session attributes, improving future calibration without manual back-office labelling.
