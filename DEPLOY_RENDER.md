# Deploy the public ReconPilot demonstration on Render (free)

This deployment-ready source tree retains the original Python/FastAPI engine, SQLite audit workflow, frontend and synthetic data. The public mode intentionally accepts only the bundled synthetic dataset and disables external model calls; the original local mode still supports arbitrary synthetic CSV uploads and optionally calls Gemini with the owner's key. Never publish your API key, private merchant records, or real payment data.

## Configure a new free Web Service
1. Create a fresh GitHub repository in your own account and commit the contents of this folder (not the ZIP itself). Do not commit the .env file, API keys or data/ directory.
2. Sign in to Render with GitHub and authorize access only to the designated project repository if possible. Choose New → Blueprint and select the repository containing render.yaml, or New → Web Service and fill:
   - Repository: your new project repo
   - Runtime: Python
   - Build command: `pip install -r requirements.txt`
   - Start command: `python -m uvicorn reconpilot.server:app --host 0.0.0.0 --port $PORT`
   - Instance plan: **Free**
   - Environment: `RECONPILOT_PUBLIC_DEMO=1`, `RECONPILOT_DB=/tmp/reconpilot.sqlite3`, `PYTHON_VERSION=3.12.8`
   - Health endpoint: /health
3. Deploy. Wait for Render to report Live, then visit the onrender.com URL, load the bundled synthetic demo, investigate a case, approve locally and export the JSON.
4. Share the verified app URL. Explain that this is the free synthetic demo, with rules-only investigation; a real Gemini demonstration needs the configured local version and screen recording.

Render free services sleep after roughly 15 minutes of no inbound requests and may take about one minute to start; SQLite records disappear after sleep/restart and the app also expires demo runs after two hours. Free plan details: https://render.com/docs/free. No paid plans or payment details are needed for this setup. Do not enable billing or add a card without approval. No model calls occur in this deployment. Production requires authentication and data isolation, secure and bounded provider call handling, rate limiting, persistent data and appropriate financial governance.
