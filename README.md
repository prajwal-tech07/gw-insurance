# ClaimSaathi

**A demonstration insurance company, "Saathi Insurance", with ten policies, built to show one thing well:
how a policy should change when the customer's life changes.**

A customer buys home insurance. Five years later they renovate the house. What does the renovation do to the
cover? What has to change in the policy? Does the premium go up, and by how much today? Which extra cover is
now worth having? ClaimSaathi answers these questions for every policy it sells, step by step, and then issues
the change as a new version of the policy.

It runs on your own computer, works offline, needs no accounts or API keys, and is available in English and
Hindi. The insurer, its products and its prices are fictional; the public rules it follows (GST, motor
third-party rates, no-claim bonus, health insurance regulations) are real and linked to their sources.

---

## The idea

A policy is priced for the life the customer has on the day they buy it. Life then moves on:

- a house is renovated, extended, let out or left empty;
- a car gets a CNG kit or new accessories, moves to a metro, or is sold;
- a person marries, has a child, takes a home loan, earns more or gives up tobacco;
- a trip gets longer, or someone else joins it.

If the policy is not updated, the cover falls behind. The customer finds out only at claim time, when the claim
is cut or refused. If it is updated, both sides gain: the customer is fully covered, and the insurer is paid
the right premium for the risk it carries.

For every change, the app works out four things:

1. **The impact on the cover**: what is now under-insured, uncovered or no longer needed.
2. **The changes required**: what must change in the policy (a higher sum insured, a declaration, a new nominee).
3. **The premium adjustment**: the premium before and after, and what is paid or refunded now for the days
   left in the policy year.
4. **The extra benefits**: add-ons worth adding (or dropping) because of the change. You can untick any of
   them and the price is worked out again.

Then the insurer decides: **approve** at once, **approve subject to a check** (a survey, a test), **refer to an
underwriter**, or **decline**. An approved change is issued as an **endorsement**: a new version of the
policy with its own document. The old version is kept, because anything that happened before the change is
settled on the old terms.

---

## The ten policies

| Policy | For | Life changes it handles |
|---|---|---|
| **Home Shield** | Owners of a house or flat | Renovation or extension, jewellery or art bought, letting the house out, moving, working from home, leaving the house empty, the yearly "is the cover still enough?" check |
| **Renter's Shield** | Tenants | New furniture or appliances, moving to another rented home, buying your own home (the policy becomes Home Shield) |
| **Car Secure** | Private cars | CNG or LPG kit fitted, accessories added, a new car, moving city, taxi or delivery use (declined: it needs a commercial policy), selling the car |
| **Two-Wheeler Secure** | Scooters and motorcycles | Accessories, a new vehicle, moving city, delivery work, selling it |
| **Term Life Protect** | Earners with dependants | Marriage, a child, a home loan, higher income, giving up tobacco, a hazardous hobby, moving abroad |
| **Accident Guard** | Personal accident cover | A new job, higher income, adventure sports, a child |
| **Travel Safe** | Trips abroad | Extending the trip, adding a country, someone joining, cancelling the trip |
| **Essential Care**, **Family Shield Plus**, **Senior Secure** | Health cover for individuals, families and seniors | A new child or spouse, a new illness, more cover, a co-pay, a room-rent waiver, porting |

Each policy page shows what it covers, its add-ons and exclusions, **what the customer gains and what the
insurer gains**, a step-by-step quote and a "buy" button.

---

## The example: a house renovated after five years

This is the brief's example, worked out by the app's own engines (figures as of 8 December 2026; the app
recalculates them for the day you run it). Open **Policy stories** to see it, or **Update a policy** to do it
yourself.

1. **2021: Anita buys Home Shield.** Her 1,200 sq ft house in Nagpur would cost ₹21,20,000 to rebuild, so
   that is the building sum insured.
2. **2022 to 2026: nothing changes, but building costs do.** By 2026 rebuilding the same house costs
   ₹26,40,000; it is still insured for ₹21,20,000, only 80% of the cost. Below 85%, every claim is cut in
   proportion (the "average clause").
3. **2026: she renovates.** 400 sq ft added, a premium finish, ₹3,00,000 of solar panels and a modular
   kitchen, a burglar alarm and smoke detectors; the house stands empty for 45 days during the work.
4. **What the insurer finds.** Rebuilding the house now costs ₹51,00,000, so it is insured for only 42% of
   its value. New fixed equipment is part of the building. The safety equipment earns discounts. The empty
   period must be declared, or theft is not covered.
5. **What changes in the policy.** Required: raise the building sum insured to ₹51,00,000 and declare the
   45 empty days. Recommended: electrical breakdown cover, alternative accommodation and an inflation guard.
6. **The premium.** ₹1,133 a year before, ₹3,213 after. She pays **₹2,040 now**, only for the 358 days left
   in the policy year. Because the cover rises by more than half, it is approved subject to a survey within
   30 days.
7. **Why it matters.** A kitchen fire causes ₹10,00,000 of damage. Without the update the policy pays
   **₹4,10,686**; with it, **₹9,95,000** (the loss less the ₹5,000 excess).
8. **The next renewal.** The inflation guard raises the sum insured with building costs, to ₹53,60,000, so it
   does not fall behind again.

---

## Try it in five minutes

1. **Policy stories** → *A home, five years on*. Read the story above, then click *Try it yourself*.
2. **Update a policy**: click a sample customer such as *Home Shield* (Anita, five years of renewals). The
   renovation is already filled in with example answers. Click *Work out the impact*. Untick an add-on to see
   the premium change. Then click *Pay ₹... and approve*.
3. Click *See all versions*: the policy now has seven versions (issued, five renewals, the endorsement), each
   with its document. Click *Preview the renewal* to see next year's policy.
4. Try other customers: **Car Secure** → *Started using the car for taxi or delivery work* is declined;
   **Term Life Protect** → *Got married* adds cover without medical tests and changes the nominee;
   **Travel Safe** → *Extending the trip* charges only the extra days.
5. **Our policies**: choose any policy, click *Get a quote* (the form starts with an example), then *Buy this
   policy*.

---

## Install and run

You need **Python 3.11+** and **Node.js 18+**.

**Windows** (in this folder):

```powershell
powershell -ExecutionPolicy Bypass -File setup.ps1   # once: installs everything, runs the tests, builds the app
powershell -ExecutionPolicy Bypass -File start.ps1   # every time
```

**macOS / Linux:**

```bash
bash setup.sh    # once
bash start.sh    # every time
```

Then open **http://127.0.0.1:8000**.

Everything is stored in one local file, `backend/claimsaathi.db`. If you used an earlier version of
ClaimSaathi, your saved health policies are kept: the app adds its new tables and removes nothing.

**Updating from an earlier version:** run `git pull`, then run the setup script again (it rebuilds the app).

### For developers

Start the backend (`start.ps1` or `start.sh`), then run `npm run dev` in `frontend/` and open
http://localhost:5173 (it forwards `/api` to the backend and reloads when you save).
API documentation: http://127.0.0.1:8000/docs

---

## How the engine decides

**The code calculates, and shows its working.** Every premium is a list of steps with the running amount:
the base rate, age or zone factors, discounts, add-ons, the claim-free discount, then GST. Nothing is hidden in
a single number.

**Underwriting has four levels**, and each reason carries its own level:

| Level | Meaning | Examples |
|---|---|---|
| Approved | Issued or changed at once | Most changes |
| Approved, subject to a check | Approved; a condition is added to the policy | A home sum insured raised by more than half (survey), a CNG kit fitted later (inspection), life cover above the medical limit (tests) |
| Needs an underwriter | Not approved online | Life cover above the income multiple, class 4 work |
| Declined | The product cannot cover it | Taxi or delivery use of a private vehicle, trips over 180 days |

Only what the change brings counts: a reason the policy already had when it was issued is not raised again.

**Pro rata.** A change in the middle of the year is charged or refunded for the days left:
`(new premium − old premium) × days left ÷ days in the period`. A few changes have their own rule: a longer
trip pays for the extra days in full, a cancelled trip refunds the premium less a ₹250 fee, and when a car is
sold the buyer pays for the no-claim bonus the seller takes with them.

**Versions.** Policy `HS-2021-000002` is version 1; its seventh version, an endorsement, is
`HS-2021-000002-E07`; its 2027 renewal is `HS-2021-000002-R2027`. A change must take effect inside the current
policy year, and not before the last change.

**Renewal** opens 60 days before the policy ends; the preview works at any time and saves nothing. At renewal
the motor no-claim bonus steps up (or resets after a claim, unless protected), the vehicle's insured value falls
with its age, the home claim-free discount grows, the inflation guard raises the building sum insured with
building costs, and a life premium stays level.

**Rules with dates and sources.** Each public rule the engine uses has the dates it applies and a link to its
source, and the engine uses the version in force on the day that matters:

- GST on individual life and health premiums: 18% until 21 September 2025, exempt from 22 September 2025.
- Motor third-party premiums: the government's rates in force from 1 June 2022 (for example ₹3,416 for a car of
  1,000 to 1,500 cc, ₹714 for a two-wheeler of 75 to 150 cc).
- No-claim bonus steps (20, 25, 35, 45, 50%) and the insured-value depreciation scale (5% up to 6 months, up to
  50% at 5 years).
- The health insurance rules (waiting periods, moratorium, porting, grace periods) from IRDAI's regulations.

The rate tables of the fictional products (home, life, accident and travel rates, add-on prices, discounts) are
the insurer's own and are illustrative.

---

## What you can do

| Tab | What it does |
|---|---|
| **Home** | What needs attention (renewals due, open conditions such as a pending survey) and a guide to the app. |
| **Our policies** | The ten policies: cover, add-ons, exclusions, who gains what, the life changes each handles; a quote with every step of the premium, and buying it. |
| **My policies** | Every customer's policy with all its versions and documents, the renewal preview and renewal, and the insurer's book: policies and premium in force by product, and the latest changes. |
| **Update a policy** | The core of the app: choose a policy and what changed, see the four answers, adjust the add-ons and approve the endorsement. Health policies are changed here too. |
| **Policy stories** | The home renovation story, and a family's health policy from purchase to claim, change and endorsement. |
| **Health plans** | The three health plans as the insurer defines them (cover rules, prices by age and zone, underwriting), with a step-by-step quote and buying. |
| **Health policy rules** | A health policy as a rulebook: can a claim be made, is the cover enough, and what a change does to future claims. |
| **Protect your cover** | For health cover: what to declare so a claim is never refused for non-disclosure, and how to stay covered when employer cover ends or you switch insurer. |

---

## Words you will see

| Term | Meaning |
|---|---|
| **Sum insured** | The most the policy pays. For a house, it should be the cost of rebuilding it, not its market price. |
| **Under-insurance (average clause)** | If a house is insured for less than 85% of its rebuild cost, every claim is paid in the same proportion. |
| **IDV (insured declared value)** | A vehicle's insured value: the showroom price less depreciation for its age. |
| **No-claim bonus (NCB)** | A discount on a vehicle's own-damage premium for each claim-free year, up to 50%. It belongs to the owner, not the vehicle. |
| **Third-party cover** | The legally required part of motor insurance, for injury or damage to others. Its premium is set by the government. |
| **Add-on (rider)** | Optional extra cover, such as zero depreciation or waiver of premium. |
| **Endorsement** | A formal change to a policy during its term, issued as a new version with its own document. |
| **Pro rata** | Charged or refunded only for the part of the period that is left. |
| **Underwriting** | The insurer deciding whether, and on what terms, to accept a risk. |
| **Life-stage increase** | Extra life cover after marriage, a child or a home loan, without medical tests if asked for within 6 months. |
| **Nominee** | The person who receives the money from a life policy. |
| **Waiting period** | Time after buying health cover before some claims are paid; accidents are covered from day one. |
| **Moratorium** | After 5 years of continuous health cover, a claim cannot be refused for non-disclosure unless there was fraud. |
| **Porting** | Moving a health policy to another insurer while keeping the waiting time already served. |
| **IRDAI** | Insurance Regulatory and Development Authority of India, the insurance regulator. |

---

## Project layout

```
backend/                     Python (FastAPI)
  app/main.py                the API; also serves the built frontend
  app/products/catalogue.py  the seven general policies: cover, add-ons, forms and life events
  app/products/plans.py      the three health plans
  app/engine/rating.py       pricing for home, motor, life, accident and travel, with underwriting
  app/engine/updates.py      the life-change engine: impact, required changes, premium, add-ons, approval,
                             endorsements and renewals
  app/engine/documents.py    policy schedules, endorsements and renewal documents
  app/engine/customers.py    sample customers (built by the engines over the years) and the insurer's book
  app/engine/stories.py      the home renovation story
  app/engine/                also the health engines: premiums, claims, rules, changes, disclosure, continuity
  app/rules/                 the date-versioned public rules (JSON), with sources
  app/evaluation/            accuracy tools and hand-checked health claims
  tests/                     181 automated tests
frontend/                    React + TypeScript (Vite)
  src/pages/                 one file per tab
  src/components/            shared building blocks (forms drawn from the engine's field list, pricing views)
setup.ps1 / setup.sh         one-time setup
start.ps1 / start.sh         start the app
```

---

## Tests

```bash
cd backend
.venv/Scripts/python -m pytest -q                 # 181 tests (on macOS/Linux use .venv/bin/python)
.venv/Scripts/python -m app.evaluation.run_eval   # the health claim engine against hand-calculated settlements
```

The tests check figures worked out by hand: the renovation numbers above, the third-party rates and
depreciation bands, the no-claim bonus steps, GST before and after 22 September 2025, the average clause,
pro-rata charges and refunds, the refusal of declined or referred changes, versions and renewals, and the
whole API.

---

## What changed from the earlier version

ClaimSaathi used to help a family with a health claim after the event: reading policy PDFs and hospital bills,
auditing settlements, analysing rejection letters and drafting complaints. It now works from the insurer's
side: providing policies and managing how they change. The document tools (policy PDF reading, bill check,
before-admission estimate, several policies, settlement audit, rejection analysis, complaints and the optional
AI reader) have been removed. Health plans, health policy rules and *Protect your cover* remain.

---

## Limitations

- **A demonstration, not an insurer.** There are no payments, logins or real policies, and the documents are
  not insurance contracts. The product rates are illustrative.
- **Some rules are "reported"**, meaning they were checked in secondary sources only. The rules table on
  *Health policy rules* shows each rule's status and source.
- **One user at a time.** The app keeps one local database; if two people change the same policy at once, the
  second is stopped with a "changed meanwhile" message rather than merged.
- **Health claims are estimates.** Costs before and after hospitalisation and the "restore" benefit are not yet
  part of the health payout maths.

---

## Sources for the public rules

- GST exemption for individual life and health insurance from 22 September 2025: [Department of Financial Services](https://financialservices.gov.in/exemption-gst-all-individual-life-insurance-and-health-insurance-policies), [Insurance FAQs (PDF)](https://financialservices.gov.in/beta/sites/default/files/2025-10/Insurance-FAQs.pdf)
- Motor third-party premiums from 1 June 2022: [Business Today](https://www.businesstoday.in/personal-finance/insurance/story/govt-notifies-increase-in-motor-third-party-insurance-premium-from-june-1-335179-2022-05-26), [Policybazaar](https://www.policybazaar.com/motor-insurance/two-wheeler-insurance/news/third-party-insurance-premiums-hiked-from-june-1-2022)
- No-claim bonus steps: [Tata AIG](https://www.tataaig.com/motor-insurance/car-insurance/no-claim-bonus-in-car-insurance), [Policybazaar](https://www.policybazaar.com/motor-insurance/car-insurance/articles/how-to-calculate-no-claim-bonus)
- Insured-value depreciation scale: [BankBazaar](https://www.bankbazaar.com/insurance/motor-insurance-guide/how-is-car-insurance-Insureds-declared-value-calculated.html), [Royal Sundaram (PDF)](https://royalsundaram.in/assets/IDV_scale_of_depreciation_policy.pdf)
- Health insurance rules: each rule in `backend/app/rules/irdai_rules.json` links to its IRDAI source.
