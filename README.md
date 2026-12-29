# ReconPilot
### Payment reconciliation and evidence-grounded exception resolution

ReconPilot is a fresh, AI-assisted prototype for a merchant operations team. It identifies inconsistencies across orders, gateway payments, refunds and settlements, gathers the source records, and proposes an investigation step requiring human review. It does **not** connect to Razorpay, access actual payment accounts, execute refunds, move money or silently adjust a ledger. This is a standalone portfolio prototype, not Razorpay software.

## Why this matters

Payments are distributed across systems that can disagree. A useful operations tool must separate confirmed discrepancies from hypotheses and avoid letting an LLM invent amounts. ReconPilot makes calculation and reconciliation deterministic; an optional Gemini integration proposes the next investigation step based on the evidence rather than changing money.

### What is implemented

- Four CSV ingestion pipelines with strict schemas, unique record IDs, capped input sizes, timezone-aware as-of cutoffs and integer minor-unit monetary arithmetic.
- Matching by order ID and payment ID. Detects 17 rule types, including missing/duplicate settlements, excess capture, under-/over-payment, fee/net discrepancies, aged/failed/over-refunds, orphan records and bad event ordering. A valid split payment or settlement still within its SLA is not treated as an error.
- Prioritized exception queue with expected/observed amounts, signed differences and source records.
- Five-stage investigation trace: detect → gather evidence → check policy → propose → queue for review. Offline mode is deterministic rules. Optional Gemini mode receives **only bundled synthetic evidence**, chooses an allowlisted investigation action, and cites supplied record IDs; invalid output or provider errors fall back visibly to rules.
- Explicit human approve/reject and rationale, optimistic concurrency, local SQLite audit trail, JSON audit export and deletion.
- Minimal responsive UI with no frontend build step, no hosted scripts or CDN dependencies.

## Quick start on Windows

Install Python 3.11+ and double-click **start_windows.bat** in the extracted ReconPilot folder, or open PowerShell there and follow the commands below. Review the included TEST_RESULTS.md for what was and was not verified.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn reconpilot.server:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000 and select **Load synthetic demo**. No account, API key, database server or npm install is needed.

Mac/Linux:
```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn reconpilot.server:app --host 127.0.0.1 --port 8000
```

API docs: http://127.0.0.1:8000/docs

### Enable the actual AI model (optional but important for an AI Builder demo)

Get your own Gemini API key via Google AI Studio. Never commit or share it. Copy `.env.example` to `.env`, enter your own key and a current model available to your API project. No credential has been included. Then restart:

```powershell
.\.venv\Scripts\python.exe -m uvicorn reconpilot.server:app --env-file .env --host 127.0.0.1 --port 8000
```

On Mac/Linux use `.venv/bin/python` instead. Load the bundled demo and select **Investigate with Gemini**. The app uses Google's stateless Interactions REST API, documented at [Interactions API](https://aistudio.google.com/docs/interactions-overview) and [structured outputs](https://aistudio.google.com/docs/structured-output). Model availability and account quota can vary; if a call fails or validation rejects the response, the UI explicitly says rules-only. The key is server-side and the app never forwards uploaded CSVs to the provider. Model calls may incur the account's API charges. The default model was selected from public documentation; test the live call using your own API key before recording.

### Docker (optional)

```bash
docker build -t reconpilot .
docker run --rm -p 127.0.0.1:8000:8000 reconpilot
```

Use `--env-file .env` only if you want the optional provider; add a local named volume for `/app/data` if you want persistence between container runs. As shipped, deployment is intended for a local demo; do not expose to public traffic with real data.

## Demo workflow

1. Load the bundled synthetic demo. View matched orders, captured volume, exception counts and the case queue.
2. Inspect **Duplicate Capture / ORD-003**: one order, two captures. Verify the signed amount difference and all three cited records.
3. Investigate in rules mode (offline) or with Gemini (configured key). Compare the suggested next action and missing evidence with source data.
4. Enter a review rationale, approve or reject the **local plan only**, and inspect the audit record. Nothing is sent to any payment system.
5. Filter by proposed/approved status; export the audit JSON. Optionally download the four CSVs and replay them as a manual upload; uploaded data cannot trigger Gemini.

## Architecture
```mermaid
flowchart TD
  A[Orders / payments / refunds / settlements CSV] --> B[Validate schema & cutoff]
  B --> C[Deterministic reconciliation: integer paise]
  C --> D[Case queue with source-record evidence]
  D --> E[Scoped evidence + merchant policy]
  E --> F{Bundled synthetic and AI enabled?}
  F -->|No| G[Rule-based plan]
  F -->|Yes| H[Gemini: hypothesis + allowlisted action + citations]
  H --> I{Validate action and evidence references}
  I -->|Reject or provider error| G
  I -->|Valid| J[Human review]
  G --> J
  J --> K[SQLite audit + JSON export]
```

```
reconpilot/engine.py      schema parsing, matching, rule evaluation
reconpilot/agent.py       bounded investigation, provider adapter and output validation
reconpilot/server.py      APIs, case state, review, persistence
reconpilot/demo.py        reproducible synthetic data and labels
reconpilot/evaluate.py    precision/recall on fixture labels
web/                     responsive HTML/CSS/JS console
sample/                  CSV fixtures, labels and evaluation report
tests/                   deterministic, API, model-contract and optional browser checks
DEMO_AND_REVIEW.md        demo recording outline and review prompts
```

## Dataset format and assumptions

| CSV | Primary ID | Important fields |
| --- | --- | --- |
| orders | order_id | amount_paise, currency, created_at |
| payments | payment_id | order_id, amount_paise, currency, status (CAPTURED/FAILED/PENDING), created_at |
| refunds | refund_id | payment_id, amount_paise, currency, status (PROCESSED/PENDING/FAILED), requested_at |
| settlements | settlement_id | payment_id, gross_paise, fee_paise, net_paise, currency, settled_at |

Use UTF-8, exact headers, INR and timezone-aware ISO-8601 dates. Each distinct primary ID occurs once; duplicates in the same export are rejected instead of guessed at. Money is a nonnegative integer in paise, not floating-point rupees. Original four CSVs are not stored; the result database stores case evidence and summaries. Default rule assumptions: 200 bps fee (2%), 48-hour settlement window, 72-hour refund window, 1-paise tolerance. These are **fictional merchant policy**, not Razorpay's actual contract, taxes, fee or settlement SLA. This v1 supports one settlement per captured payment; grouped payout batches, holidays, multi-currency, chargebacks, tax, adjustments, refunds netted into settlement, settlement corrections and acquirer reconciliation are out of scope. Refunds are evaluated separately. Matching a captured amount does not mean a payment is fully settled. Signed deltas are per exception and must not be summed as total loss: related exceptions may overlap.

## Reproducibility

```powershell
.\.venv\Scripts\python.exe -m reconpilot.demo
.\.venv\Scripts\python.exe -m reconpilot.evaluate
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The dataset contains 48 curated order scenarios (16 scenario types repeated with varying amounts), 54 payment records, 15 refund records, 51 settlements and 39 expected exceptions. The deterministic evaluation found 39 true positives, 0 false positives, 0 false negatives (precision/recall/F1 = 1.0 **on this generated suite only**), not field performance or model accuracy. Labels are explicitly specified by fixture scenarios; the detector never consumes labels. Add unfamiliar edge cases and real-world anonymous test data in a secure private environment before claiming broader generalization.

The test suite verifies schema failures, reconciliation, under/overage, no premature alerts, human review and export, run isolation, stale update rejection and mocked model responses (including fabricated citations and unsafe actions). A live Gemini request needs the user's own key; mocked checks are not live API verification. Optional local browser smoke test: `pip install playwright`, `python -m playwright install chromium`, then `python tests/browser_smoke.py`.

## Intended scope and safety

This is a local, synthetic-only prototype. Run IDs are unguessable but there is no production user identity, tenant/access model or rate limiting. A public deployment needs authenticated authorization, CSRF protection, storage limits, server-side session management, retention controls, provider data-governance review and secure secret handling. The LLM response is advisory and can still be wrong even if references are valid. Approval records the review of a proposed investigation action, not resolution of a money discrepancy. No mutation of source data, secrets in UI, live gateway or automatic fund movement.

## Ownership and challenge preparation

This initial implementation was produced with AI assistance at the applicant's request. Treat it as a starting point: run it, review the source, add a meaningful change/test scenario that you personally design, choose the final product tradeoffs and record your own authentic demo. Explain accurately which parts you built or changed and which were AI-assisted. Do not claim production usage, live model validation, or independently authored work you did not perform. The challenge asks for fresh work and prioritization of core logic; the repository is new, but the applicant still needs to be able to defend the choices and demonstrate it working.

Razorpay's [AI Builders page](https://razorpay.com/ai-builders/) and [application form](https://razorpay.typeform.com/to/Aj64eENJ) describe the challenge. This prototype was not submitted.
