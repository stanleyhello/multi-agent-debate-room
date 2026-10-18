# Debate Orchestrator

Initial Python 3.12 microservice using FastAPI, Uvicorn, and the Google Cloud AI
Platform SDK (`google-cloud-aiplatform`). It calls Llama 3.3 70B Instruct through
Vertex AI MaaS; no model deployment or GPU provisioning is required.

This first version provides a single model completion, not a multi-agent debate
loop, persistence, or a judge. It is separate from the existing backend and is
not automatically deployed by the repository deployment workflow.

## Google Cloud prerequisites

1. Use a billing-enabled GCP project and enable `aiplatform.googleapis.com`.
2. Enable the **Llama 3.3 70B Instruct API Service** model in Model Garden and
   accept its terms. Confirm availability and quota in `us-central1`.
3. Give the caller the Vertex AI User role (`roles/aiplatform.user`) or equivalent
   prediction permissions.
4. For local development, run `gcloud auth application-default login`. This is
   distinct from `gcloud auth login`. If necessary, set the ADC quota project
   with `gcloud auth application-default set-quota-project YOUR_PROJECT_ID`.

On Cloud Run, use an attached service account with these permissions. Do not
copy credentials into the container or commit service account keys.

## Local setup (PowerShell)

From the repository root:

```powershell
Set-Location midtier\ms_debate_orch
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Edit `.env` using `.env.example` as the template. If `.env` already exists,
add the missing settings without overwriting existing values.

| Variable | Default | Purpose |
| --- | --- | --- |
| `GOOGLE_CLOUD_PROJECT` | Required | GCP project ID or number |
| `GOOGLE_CLOUD_LOCATION` | `us-central1` | MaaS region |
| `LLAMA_MODEL_ID` | `meta/llama-3.3-70b-instruct-maas` | Model sent to the chat API |
| `LLAMA_TIMEOUT_SECONDS` | `60` | SDK request deadline, greater than 0 and at most 300 seconds |
| `FRONTEND_ORIGINS` | Local Vite origins on ports `5173` and `4173` | Comma-separated browser origins allowed to call the API |

Settings load from `.env` in the working directory; process environment
variables take precedence. The service fails startup if configuration or ADC
discovery fails. The SDK manages authentication and access-token refresh.

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8080 --reload
```

Interactive API documentation: <http://127.0.0.1:8080/docs>.

For **Git Bash on Windows**, use forward slashes (from the repository root):

```bash
cd midtier/ms_debate_orch
./.venv/Scripts/python.exe -m uvicorn main:app --host 127.0.0.1 --port 8080 --reload
```

## API

- `GET /health`: `{"status":"ok"}`. Liveness only; does not invoke the model or
  prove that MaaS access and quota are working.
- `POST /chat/completions`: send a conversation to the configured Llama model.

```powershell
$body = @{
    messages = @(
        @{ role = "system"; content = "You are a concise, evidence-based debater." }
        @{ role = "user"; content = "Make an opening argument for public transit." }
    )
    max_tokens = 256
    temperature = 0.7
} | ConvertTo-Json -Depth 5

Invoke-RestMethod -Method Post `
    -Uri http://127.0.0.1:8080/chat/completions `
    -ContentType "application/json" -Body $body
```

Response shape:

```json
{
  "id": "chatcmpl-example",
  "model": "meta/llama-3.3-70b-instruct-maas",
  "choices": [
    {
      "index": 0,
      "message": {"role": "assistant", "content": "Public transit..."},
      "finish_reason": "stop"
    }
  ],
  "usage": {"prompt_tokens": 30, "completion_tokens": 20, "total_tokens": 50}
}
```

`usage` is `null` if the provider omits it. `finish_reason` is preserved so
callers can distinguish normal completion from output-token truncation.

The frontend chat uses `VITE_LLAMA_API_URL` to select this service; it defaults
to `http://127.0.0.1:8080`. Set it to the service URL when building the frontend
for a different environment, and set `FRONTEND_ORIGINS` to the exact frontend
origin(s) for browser access. CORS is not authentication; keep deployed
instances private as described below.

Requests accept 1-100 nonblank text messages with `system`, `user`, or
`assistant` roles, including at least one non-system message. A `system` message
sets instructions; it is not conversation input on its own. To start a
conversation, include a `user` message containing your prompt.
`max_tokens` defaults to 1024 (range 1-8192); `temperature`
defaults to 0.7 (range 0-2). Provider context limits still apply.
Unknown fields are rejected, including per-request model overrides and
`stream`. Streaming is intentionally not exposed in this first version.

The adapter uses the SDK's v1beta1 `PredictionServiceClient.chat_completions`
with `projects/PROJECT/locations/REGION/endpoints/openapi`, a JSON `HttpBody`,
and `stream=false`. SDK response bodies are assembled and validated before
returning. Blocking SDK work runs in FastAPI's thread pool, and the client
transport is closed on shutdown. Automatic generation retries are disabled
to avoid duplicate work and charges.

Errors return FastAPI's `{"detail":"..."}` shape; request-validation errors
use a list of field errors in `detail`.

| HTTP status | Meaning |
| --- | --- |
| 422 | Invalid API request |
| 429 | Provider quota or rate limit |
| 502 | Upstream failure (including permission denial) or malformed response |
| 503 | Provider unavailable or credential refresh failure |
| 504 | Provider deadline exceeded |

### Testing in Swagger

Open `/docs`, expand `POST /chat/completions`, and select **Try it out**.
The example includes a `user` prompt and is ready to execute. If the page was
already open before an update, reload it to fetch the new example.

A request containing only `{"role":"system","content":"string"}` previously
reached Vertex AI and produced `InvalidArgument: Model input cannot be empty`,
which appeared as HTTP 502. System-only requests now return HTTP 422 locally
without invoking the model. Use a `user` message, optionally preceded by
`system` instructions.

Provider exception text, prompts, and credentials are not included in error
responses or application error logs.

## Verification

Offline tests use a mocked SDK and require neither ADC nor paid model calls:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s . -p "test_*.py" -v
```

For a **live, billable** smoke test after configuring ADC and the project:

```powershell
.\.venv\Scripts\python.exe llama_test.py
```

The original standalone sample now uses the same SDK adapter and settings as
the service. Unlike its original streaming implementation, it prints a complete
response; errors propagate with a nonzero exit code. Importing it makes no
network calls.

## Container

From this directory:

```powershell
docker build -t debate-orchestrator .
```

The image runs as a non-root user, listens on `0.0.0.0`, and respects Cloud Run's
`PORT` variable (default 8080). Supply the settings as environment variables
and use the runtime service account for ADC. Local host ADC is not automatically
available inside Docker.

This API has no application-level caller authentication. Keep local access on
loopback and deploy it as a **private Cloud Run service requiring authenticated
invocation**; do not allow unauthenticated access to a billable model endpoint.
Use a Cloud Run request timeout longer than `LLAMA_TIMEOUT_SECONDS`.

## References

- [Google Cloud: call open model APIs](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/maas/call-open-model-apis)
- [Google Cloud: Llama 3.3](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/partner-models/llama/llama3-3)
- [AI Platform SDK PredictionServiceClient](https://docs.cloud.google.com/python/docs/reference/aiplatform/latest/google.cloud.aiplatform_v1beta1.services.prediction_service.PredictionServiceClient)
