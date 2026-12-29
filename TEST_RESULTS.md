# Verified test results (development machine, 29 December 2026)

- `python -m unittest discover -s tests -v`: 24 test methods passed (includes 48 individually checked curated scenarios, input validation, workflow and mocked provider behaviors).
- `python -m reconpilot.evaluate`: 39 expected exceptions, 39 true positives, zero false positives, zero false negatives, F1 1.00 on generated **synthetic** labels. See sample/evaluation.json.
- `node --check web/app.js`: passed.
- Live localhost Uvicorn HTTP smoke check: fetched homepage and JavaScript, created synthetic run, posted an investigation, approved the proposed action, retrieved export; all passed.
- Full interactive browser smoke test could not run because the development computer lacks a working Chromium executable and the approved package download returned HTTP 403. The optional test is included to run on your machine; visually inspect the UI yourself.
- A live Gemini request was not tested without the applicant's API key. Model response validation, fabricated citation rejection, unsafe action rejection and upload isolation were tested via mocked callbacks. Provider availability may differ. Confirm the actual model mode before making a recorded demo.
- Docker image build and Windows start script were not executed on a Windows or Docker host.

These results are not production accuracy, third-party validation, or a guarantee of shortlisting.
