# Local development

This is a guide to current instructions to runs this application locally 
for development.   It describes starting the React frontend and the 
`ms_debate_orch` FastAPI microservice locally. The orchestrator calls the 
managed Llama 3.3 70B Instruct model through Vertex AI; the model itself 
is a backend service hosted by Google Cloud and is not started on your 
development machine.

## Prerequisites

- Windows, PowerShell, Git, and Node.js 22 or newer.
- Python 3.12 and the Python launcher (`py`).
- A Google Cloud account with access to the project and permission to use
  Vertex AI.
- gcloud must be set to GOOGLE_CLOUD_PROJECT=project-ae205225-2ad4-4410-9fd
- The Cloud SQL instance and Vertex AI Llama model access configured in GCP
  (see below).

## Configure Google Cloud access

1. Install the Google Cloud CLI (`gcloud`) using Google's
   [Windows installation instructions](https://cloud.google.com/sdk/docs/install-sdk#windows).
   Run the downloaded installer, then open a new PowerShell window and check
   the installation:

   ```powershell
   gcloud --version
   ```

2. Sign in to the CLI and select the development project. The GCP repository's
   project is `project-ae205225-2ad4-4410-9fd`

   ```powershell
   gcloud init
   gcloud auth login
   gcloud config set project project-ae205225-2ad4-4410-9fd
   gcloud config get-value project
   ```

   `gcloud auth login` signs the CLI in. The orchestrator's Python Google
   Cloud SDK uses **Application Default Credentials (ADC)**, which is a
   separate login. Create ADC credentials for local API access:

   ```powershell
   gcloud auth application-default login
   gcloud auth application-default set-quota-project project-ae205225-2ad4-4410-9fd
   ```

   If setting the quota project is denied, ask a project administrator for
   `serviceusage.services.use` permission or follow your team's ADC setup.
   Do not download service-account keys or commit credentials.

3. Make sure Vertex AI is enabled and your account has Vertex AI User
   (`roles/aiplatform.user`) or equivalent prediction permissions:

   ```powershell
   gcloud services enable aiplatform.googleapis.com --project=project-ae205225-2ad4-4410-9fd
   ```

   TJT setup Google Cloud Model Garden APIs in our project and enabled
    the **Llama 3.3 70B Instruct API    Service**, that should not be necessary to 
    setup again.  TJT accepted its terms, and confirm availability and quota in
   `us-central1`. Vertex AI serves this managed model; there is no local model
   process to launch.

4. CLOUD SQL must be running for saving data.  TJT setup. 
   instance is `debate-db` in `us-west1`. In the Google Cloud Console, open
   **Cloud SQL**, select `debate-db`, and start it if it is stopped. Check its
   state with:

   ```powershell
   gcloud sql instances describe debate-db `
     --project=project-ae205225-2ad4-4410-9fd `
     --format="value(state)"
   ```

   The instance connection name is
   `project-ae205225-2ad4-4410-9fd:us-west1:debate-db`. Starting the instance
   may incur charges. The current frontend and `ms_debate_orch` Llama chat do
   not yet read or write Cloud SQL; this prerequisite keeps the GCP database
   available for application development as database integration is added.

## Start the orchestrator

Open a PowerShell terminal at the repository root:

```powershell
Set-Location midtier\ms_debate_orch
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Edit `midtier\ms_debate_orch\.env` and set `GOOGLE_CLOUD_PROJECT` to
`project-ae205225-2ad4-4410-9fd` (or your configured project). The example
already sets the Llama model ID, `us-central1` location, timeout, and local
frontend CORS origins. Keep credentials out of `.env` and rely on ADC.

Start the microservice:

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8080 --reload
```

Leave this terminal running. Verify that the service is up at
<http://127.0.0.1:8080/health>; interactive API documentation is at
<http://127.0.0.1:8080/docs>. The health endpoint checks liveness only. A
successful Llama request also requires model access and quota in GCP.

## Start the frontend

Open a second PowerShell terminal at the repository root:

```powershell
Set-Location frontend
npm ci
npm run dev
```

Open the local URL printed by Vite, normally <http://127.0.0.1:5173>. The chat
uses `http://127.0.0.1:8080` by default. To use another orchestrator URL, set
`VITE_LLAMA_API_URL` before starting Vite, for example:

```powershell
$env:VITE_LLAMA_API_URL = "http://127.0.0.1:8080"
npm run dev
```

The orchestrator must allow the frontend's exact origin in `FRONTEND_ORIGINS`
for browser requests. Its defaults already include the local Vite origins on
ports `5173` and `4173`.

## Tests

Run the frontend production build and browser tests from `frontend`:

```powershell
npm run build
npm test
```

Run the orchestrator's offline unit tests from `midtier\ms_debate_orch`:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s . -p "test_*.py" -v
```

The orchestrator unit tests mock Vertex AI and do not make billable model
requests. Sending a message in the frontend chat does call Vertex AI and may
incur charges.
