# Diagnostic Assist Take-Home

The take-home assignment for the Software Engineer role on InsightLoop at Coresystems.

**Timebox: 3 hours max.** Followed by a 40-minute conversation where we go through your submission together.

We are not looking for a finished system — three hours is nowhere near enough for that, and we know it. We are looking at how you reason about a problem that has no single right answer.

- Job ad: https://join.com/companies/coresystems/16992346-software-engineer-pirate-and-architect
- Send your submission together with your CV to **insightloop-engineering@coresystems.ch**

## Context

We serve field-service organisations. When a machine breaks, someone opens a service case containing a free-text description of the problem. A dispatcher then decides what to tell the technician, which parts to load on the van, and how urgent the visit is. Later the technician arrives on site and works out what is actually wrong.

Both of them are doing the same thing today: reading vague free text and filling the gaps from experience. We want to build a system that helps with three things:

1. Understanding what is actually wrong with the machine.
2. Knowing what else is worth asking or checking before committing to a diagnosis.
3. Seeing the most probable causes — and how probable each one is — so the right technician arrives with the right parts.

For the business, success means more problems fixed on the first visit. How you build the system is entirely up to you.

## What data you have

A corpus of closed historical cases:

- ~100,000 closed cases, growing by roughly 500 per day.
- Fields per case: `case_id`, `equipment_family`, `equipment_type`, `created_at`, `language`, `customer_description`, `technician_notes`, `parts_replaced`, `resolution_text`.
- An `equipment_family` groups several similar `equipment_type`s.
- `customer_description` is written by the customer or a call-centre agent. `technician_notes` are written on a phone, on site, in a hurry.
- Text is multilingual — mostly DE, EN, FR, IT, sometimes mixed within one case.
- `resolution_text` is present in about 85% of cases. There is no symptom taxonomy and no root-cause field — nobody has ever labelled this data.
- Case volume is very unevenly spread across equipment types: a handful of types account for most of the corpus, while many have only a few dozen cases.

## Constraints

- Whoever uses this is not sitting comfortably — on the phone with a customer, or standing in front of a broken machine. The first useful output should appear within 3 seconds (p95); deeper results may take somewhat longer.
- Assume any technology you consider appropriate is available. Running costs should stay reasonable for a system of this size.

## Sample data

[`sample_cases.json`](sample_cases.json) contains 22 cases pulled from the corpus. It is not statistically representative, but nothing in it is unusual for this data.

## What to deliver

### 1. What the product actually is

Before any technical design, describe the thing you are building as the person using it would experience it.

Roughly, we expect something along these lines: someone describes the problem they are looking at, in their own words; in one step or several, the system works with them on that description; and at the end they are looking at a list of possible root causes with a probability against each one. Tell us how that actually plays out: who the user is, what the interface shows and what they do at each step, and what brings the whole thing to an end.

Then take one case from the sample data and walk us through it exactly as it would happen.

Plain prose or a rough sketch is fine — we are not asking for visual design. We are asking you to decide what the product is, because everything in your technical design follows from it.

### 2. A design note (2–3 pages)

The pipeline you would build: its stages, the key technical decisions, and what each decision costs you.

We want detail about how you handle the data, and specifically:

- **The algorithms.** Name the established ones you would use, or describe any you have devised yourself, and say why you chose them over the obvious alternatives.
- **The data structures.** What you store, what a single record actually looks like, and how a new case gets matched against 100,000 old ones.
- **The processing.** How you would load the 100,000 existing cases, and how you would keep up with the ~500 arriving each day.
- **The failure modes.** Wherever a step could break or quietly produce nonsense, say how you would find out.
- **The stack.** What you would build this on. We run on AWS, so name the services, storage and libraries you would use for the backend, and what you would build the frontend with. Say why, and where your choice would start to hurt.

Be specific enough that we can agree or disagree with you in the follow-up.

### 3. One component, implemented

Pick the single part of your design you consider riskiest — most likely to be the thing that makes the whole system not work — and build it against the sample data. Say in one paragraph why you picked that part.

Write it in Python, structured the way you would structure it in a production codebase.

You do not need to make it work end to end. Three hours is not enough for that, and we are not looking for it. Lay out the steps the component goes through, implement the ones that carry the interesting decisions, and mock or stub the rest — with a short note at each stub saying what the real implementation would do and how. We are reading the structure of your solution and the quality of the parts you chose to write, not the completeness of the whole.

### 4. How you would know it works

Short section, describing the approach you would take. What you would measure, how you would get something to measure against, and what result would make you stop and rethink the approach.

### 5. What you cut

A list of the things you decided not to do, or not to go deep on, and why. This section counts.

## Rules

You can use AI tools. We do, all day. Two things we ask in return:

- Note briefly where you used AI and where you overrode it — a place where the model suggested something and you decided differently, and why.
- Be ready to defend what you send us — every number, threshold and design choice — in the follow-up.

We respect your time. Three hours, then stop and send what you have. We are entirely happy to receive an incomplete solution — we would rather see a half-built idea you understand completely than a finished one you cannot explain. For whatever you did not get to, just tell us what you would implement next and how you would go about it.

## How we will read it

We are not checking whether you arrived at a particular architecture — several very different designs are good answers here. We are reading for whether you found the hard parts of this problem, made a decision about them, and were honest about what your decision costs.

## How to submit

Send the design note, your code, and anything else you produced to **insightloop-engineering@coresystems.ch** — a zip or a link to a repository both work. Attach your CV to the same email.
