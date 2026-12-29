# Your review and demo checklist

This is a fresh AI-assisted project; use your own explanations and improve it before applying. Razorpay asks for a working demo or a roughly two-minute screen recording. No real data or real API account should be placed in the demo.

## Before recording
- [ ] Run local app with the four synthetic files.
- [ ] Read engine.py (what does a financial exception mean?) and agent.py (what can the model actually do?).
- [ ] Configure your own Gemini key (do not show it in the recording), run the actual model and verify it says Gemini rather than fallback.
- [ ] Inspect a missed-settlement case and duplicate capture. Manually recompute expected vs observed from evidence.
- [ ] Make one distinct contribution. For example, define and test a partial settlement policy, add business-day SLA support, or add a test for an edge case you identify. Explain why you prioritize that feature over UI polish.
- [ ] Run the tests and update evaluation only with real measured results.
- [ ] Remove any credentials from file history; use synthetic input only.
- [ ] Create a fresh Git repository yourself and push the reviewed code, then record your own demonstration. No application is submitted by this project.

## Suggested timing (not a scripted application response)
- 0–15s: introduce the concrete merchant ops problem and scope.
- 15–35s: load CSVs, show the dashboard, identify a discrepancy.
- 35–65s: inspect duplicate capture evidence and deterministic amount difference; explain why split payments are not automatically duplicates.
- 65–90s: run Gemini investigation (or explicitly say rules mode if model unavailable), show the evidence-scoped hypothesis, missing evidence, and recommended next check.
- 90–110s: locally approve/reject with your own rationale, show audit trail and export.
- 110–120s: explain the business boundaries and one feature you chose to implement next.

## Questions to be ready to answer in your own words
- Why should financial arithmetic use integer paise rather than floats or generated LLM content?
- How does reconciliation distinguish legitimate split payment from two captured payments exceeding the order amount?
- Why does the missing-settlement rule wait for the service-level window?
- What assumptions make this prototype unsuitable for real settlement files?
- How do you stop the model from suggesting disallowed actions or inventing references?
- Why is a valid citation not proof that the entire narrative is true?
- How will you prevent two operators from overwriting a decision in flight?
- What did you personally implement, improve, test and decide? What did you use AI for?
- How would you handle multi-currency, gateway batch settlements and idempotent ingestion if moving toward production?
