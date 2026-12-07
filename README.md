# ClaimSaathi

**A free helper for Indian families with health insurance: understand your policy, know what a hospital
stay will cost you, and get back money the insurer wrongly cut.**

It runs on your own computer, works offline and free (AI is optional), and is available in English and Hindi.

---

## Why this exists

Most health insurance claims in India are approved, but many are paid only in part, and families rarely
know why. The money is lost in places that are hard to see:

- **Room-rent limits.** Choose a room above your policy's limit and the insurer cuts not only the rent
  but also a share of the doctor, nursing and operation charges (a *proportionate deduction*).
- **Deductions nobody explains.** Settlement letters list cuts like "non-payable items" or "reasonable
  and customary charges" without the working, so a family cannot tell a fair cut from a wrong one.
- **Things left off the proposal form.** A forgotten illness or medicine can get a claim rejected years
  later for "non-disclosure".
- **Gaps when cover changes.** When a job ends, the employer's cover ends with it. A new policy makes
  every existing illness wait again, often for three years.

ClaimSaathi works all of this out with the same rules the insurer must follow: your policy's terms and
the regulator's (IRDAI's) rules, each with its date and source.

---

## What you can do

Each item below is a tab in the app, grouped by when you would need it.

### Before you buy, renew or change a policy

| Tab | What it does |
|---|---|
| **My policies** | Upload your policy PDF. It reads the key terms (cover, room-rent limit, co-pay, waiting periods, exclusions) and shows the page and sentence each one came from. It also finds benefits people forget to use (free health check-up, ambulance, AYUSH and more) and reminds you before the renewal date. |
| **Policy rules** | Your policy explained as plain rules: who is covered, what it pays and when each waiting period ends. Ask *Can I claim for this?* and *Is my cover enough?*, and see what a change (more cover, a new member, a new illness) does to the premium and to future payouts. Every change is kept as a dated version. Part 6 lists every IRDAI rule the app uses. |
| **Insurance plans** | See how an insurer defines and prices a plan, get a quote for your family with every step of the premium shown, and "buy" it. The plans and prices are made-up examples. |
| **Protect your cover** | Two checks. **What to declare:** every illness, medicine, test, operation and habit, with the reason it must (or may) be declared, and a dated record to keep. **How to stay covered** when employer cover ends or you switch insurer: the options side by side, the date each illness is covered again, and any gap. |

### Before a hospital stay

| Tab | What it does |
|---|---|
| **Before admission** | Enter the hospital's estimate and room options. See what the insurer pays for each room, why a costlier room costs you far more than the extra rent, the questions to ask the insurance desk, and the documents to collect. |

### After discharge

| Tab | What it does |
|---|---|
| **Bill check** | Upload the final bill (PDF, CSV, text or photo). Each line is checked against IRDAI's lists of items insurers may leave out, and the payout is worked out step by step with the rule behind every cut. It also tracks bills for care after discharge. |
| **Several policies** | Have an employer policy, a personal one and a top-up? Find the order of claiming that leaves you paying the least and protects your no-claim bonus. |

### When the insurer pays less, or says no

| Tab | What it does |
|---|---|
| **Settlement audit** | Paid only in part? Enter the bill, the policy and the settlement letter. Every deduction is marked *likely wrong*, *insurer must justify* or *matches your policy*, and you get the amount to ask back. |
| **Claim rejected** | Paste the rejection letter. Each reason is judged against the rules in force at the time, and similar consumer court rulings are shown. |
| **Complaints** | Ready-to-send letters for the insurer, IRDAI's Bima Bharosa portal and the Insurance Ombudsman, plus a tracker for each deadline. |

### Learn how a policy works

| Tab | What it does |
|---|---|
| **Policy journey** | One family's policy followed over several years: bought, claimed on, changed after a new illness and a baby, then claimed on again. Every number is worked out live by the engine. |

The **Home** page shows what needs your attention: renewals due, complaint deadlines and post-discharge bills.

---

## Try it in five minutes

Every tab has a sample button. Three good places to start:

1. **A claim that was cut.** Open *Settlement audit* and click *Try the full sample*. A ₹1,53,900 bill
   was paid ₹1,07,967. The audit finds ₹11,167 cut against the policy's own rules and ₹14,900 the insurer
   has not justified, then drafts a complaint asking for ₹26,067.
2. **A family buying a policy.** Open *Protect your cover* and click *Try an example family*. Ravi takes
   Metformin (which insurers read as diabetes) and smokes; Meera had jaundice in 2018. See what each person
   must declare, and what happens when Ravi's employer cover ends.
3. **A policy of your own.** Open *My policies*, click *Try the sample policy* and save it. Then use it in
   *Before admission* and *Bill check*.

The project folder also has sample PDFs to upload: a policy (`sample-policy-demo.pdf`), a hospital bill
(`sample-bill-demo.pdf`) and four insurer letters (`sample-letter-*.pdf`). All samples are fictional.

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

**Your data stays on your computer.** Uploaded files are read in memory and never stored. Health details
on the Protect page are never stored. Only what you choose to save (policies, plans, complaint trackers,
post-discharge bills) goes into one local file, `backend/claimsaathi.db`.

### AI is optional

Everything works without AI, using the built-in rule-based reader. To let Claude read policies too (and
polish complaint letters), copy `backend/.env.example` to `backend/.env` and set `ANTHROPIC_API_KEY`.

- The AI only **reads**; it never calculates money.
- Every value it reads must come with a quote that is found word for word in the PDF.
- Where the AI and the rule-based reader disagree, you are asked to confirm.
- The default model is `claude-opus-5-5`; set `CLAUDE_MODEL=claude-haiku-5-5` for a lower cost. A policy
  is read once, and all calculations afterwards are free.

**Photos and scanned PDFs** need [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) and
`pip install pytesseract pillow` inside `backend/.venv`. Text PDFs, CSV files and typed bills work without it.

### For developers

Start the backend (`start.ps1` or `start.sh`), then run `npm run dev` in `frontend/` and open
http://localhost:5173 (it forwards `/api` to the backend and reloads when you save).
API documentation: http://127.0.0.1:8000/docs

---

## How it works

```
Policy PDF ........ -> terms, each with its page and quote -> you confirm -> saved policy
Hospital bill ..... -> bill lines -> classified (IRDAI lists, rules, ML model)
                                  -> claim engine -> payout, with the rule behind every cut
Settlement letter . -> deductions -> each compared with what the engine allows -> amount to ask back
Rejection letter .. -> reasons -> judged against dated IRDAI rules + similar court rulings
                                  -> complaint letters -> deadline tracker
Family health ..... -> what to declare, and the dates each illness is covered under each option
```

Four ideas hold it together:

1. **AI reads, code calculates.** Payouts are worked out by plain Python in a fixed order: hospital
   discount → waiting periods → items insurers may leave out (IRDAI Lists I–IV) → room-rent limit and
   proportionate cut (only on nursing, doctor and operation charges, never on medicines, tests, implants
   or ICU) → ICU limit → sub-limits → deductible and co-pay → sum insured and bonus. The same input always
   gives the same answer.
2. **Every rule has a date and a source.** `backend/app/rules/irdai_rules.json` holds 33 rules, each with
   its start and end date, a link to its source, and a status: `in_force` (checked in IRDAI's own text) or
   `reported` (checked in secondary sources only). The rule in force on the date that matters is used: for
   example, the moratorium changed from 8 years to 5 years on 1 April 2024.
3. **The audit never guesses.** A deduction is called *likely wrong* only when it is more than the engine
   itself allows for those bill lines. Cuts it cannot check from the policy (reasonable-and-customary
   charges, package rates, no reason given) are marked *insurer must justify*, because IRDAI requires the
   insurer to give the reason for every deduction.
4. **Policies change, and each claim is judged on the right version.** Every change creates a new version
   with its endorsement. Extra cover serves its own waiting periods. A claim is judged on the version in
   force on the day of admission.

---

## Words you will see

| Term | Meaning |
|---|---|
| **Sum insured** | The most the policy pays in a policy year. |
| **Room-rent limit** | The most the policy pays for the hospital room per day, for example 1% of the sum insured. |
| **Proportionate deduction** | If your room costs more than the limit, the insurer pays only that share of related charges too. A ₹6,000 room on a ₹4,000 limit means it pays two-thirds of the doctor, nursing and operation charges. |
| **Co-pay** | The share of every claim you pay yourself, for example 20%. |
| **Deductible** | The amount you pay before the policy pays anything (common in top-up plans). |
| **Waiting period** | Time after buying before some claims are paid: usually 30 days for any illness, about 2 years for listed illnesses, and up to 3 years for pre-existing ones. Accidents are covered from day one. |
| **Pre-existing disease** | An illness found or treated in the 36 months before the policy starts (48 months for policies before 1 April 2024). |
| **Moratorium** | After 5 years of continuous cover, the insurer cannot reject a claim for non-disclosure unless there was fraud. |
| **Porting** | Moving your policy to another insurer while keeping the waiting time you have already served. |
| **Endorsement** | A formal change to a policy during its term, such as more cover or a new member. |
| **IRDAI** | Insurance Regulatory and Development Authority of India, the insurance regulator. |
| **Bima Bharosa** | IRDAI's online portal for complaints against insurers. |
| **Insurance Ombudsman** | A free body that settles disputes between policyholders and insurers. |

---

## Project layout

```
backend/                Python (FastAPI)
  app/main.py           the API; also serves the built frontend
  app/engine/           the calculations: claim engine, waiting periods, estimates, several policies,
                        premiums and underwriting, policy changes and versions, disclosure, cover continuity
  app/analyzer/         rejection letters and settlement audits
  app/extraction/       reading PDFs, bills and photos; rule-based and AI policy readers
  app/complaints/       letter drafting and deadline tracking
  app/precedents/       consumer court rulings: data, search, CSV import
  app/rules/            the date-versioned IRDAI rules (JSON)
  app/products/         example insurance plans (fictional)
  app/evaluation/       accuracy tools and hand-checked test claims
  tests/                207 automated tests
frontend/               React + TypeScript (Vite)
  src/pages/            one file per tab
  src/components/       shared building blocks
setup.ps1 / setup.sh    one-time setup
start.ps1 / start.sh    start the app
sample-*.pdf            sample documents to try
```

---

## Tests and accuracy

```bash
cd backend
.venv/Scripts/python -m pytest -q                 # 207 tests (on macOS/Linux use .venv/bin/python)
.venv/Scripts/python -m app.evaluation.run_eval   # the engine against hand-calculated settlements
.venv/Scripts/python -m app.evaluation.classifier_eval
```

- The claim engine matches all 5 hand-calculated claims exactly (`app/evaluation/cases/`).
- The bill-line classifier scores 92.6% (rules + model) against 80.1% (model alone) in 5-fold
  cross-validation. The training lines are written examples, so this is not yet a real-world figure.
- The policy reader was checked against a real 37-page policy wording (Arogya Sanjeevani). The benefits
  finder was checked against four public policy documents: every quote it shows is found word for word.

**For real accuracy figures**, collect 30–50 settled claims. Copy
`app/evaluation/cases/_template_real_claim.json`, fill it in from the settlement letter (without personal
details) and run `run_eval`. Real bill lines can be added to `app/data/bill_training.csv`.

### Adding court cases

Insurance Ombudsman awards are not public, so the 12 rulings included come from consumer commissions, each
linked to its source. To add more, put them in a CSV with the fields of `Case` in `app/models.py` and run:

```bash
.venv/Scripts/python -m app.precedents.import_cases my_cases.csv
```

---

## Limitations

- **Results are estimates.** Insurers can have policy-specific rules the app does not capture. Check the
  terms it reads against your policy before relying on them.
- **Some rules are "reported"**, meaning they were checked in secondary sources only. Check IRDAI's website
  before using one in a dispute. The rules table in *Policy rules* shows each rule's status and source.
- **The settlement audit is only as right as the policy terms entered.** A rule the app does not know (a
  cap for one disease, a network hospital's package rate) can make a fair cut look *likely wrong*. Ask the
  insurer for its working before you claim the money back.
- **The medicine list covers common examples only.** Declare every medicine taken regularly, and answer
  every question on the insurer's own proposal form. The declaration record's fingerprint shows the record
  was not changed after it was made; it is not legal proof of what the insurer was told, so keep a copy of
  the signed form.
- **Converting group cover is up to the group insurer** (whether it is offered, by when and at what price).
  Get its terms in writing.
- Costs before and after hospitalisation and the "restore" benefit are not yet part of the payout maths.
- A hospital discount is spread across all bill lines. If only some items were discounted, enter those lines
  at their discounted amount.
- With several policies, the app assumes each insurer pays the unpaid part of each line under its own
  terms. Insurers can differ in practice, so keep every settlement letter.
- The court-case collection is small (12 rulings, mostly won by policyholders), so treat its figures as a
  rough guide.
- The example plans and premium rates are made up. They are not any insurer's real prices.

**This is not legal or insurance advice.** Explaining policies and drafting complaints is fine;
recommending or selling policies would need an IRDAI licence.
