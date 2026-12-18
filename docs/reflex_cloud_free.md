# Native Reflex Cloud Free deployment

This branch prepares the original Reflex application for the user's verified Free Reflex project. It preserves the academic/local RAG implementation and does not modify local `.env`, Chroma data, audit records, uploads, or the existing Reflex deployment.

## Verified account and resource limits

On 2026-12-18, the authenticated Reflex CLI identified a Free account and a `Default Project` with a quota of **1 CPU, 1.024 GB RAM, one deployment**, zero apps, and zero deployments. The account reported no compute usage. The currently exposed `c1m1` machine matches that project quota. Region `sin` (Singapore) is listed by the hosting API and is configured in `cloud.yml`. Larger machine types are visible in the catalog but exceed this project's verified allowance and are not selected.

The account/project data was queried with `reflex cloud whoami --json`, `reflex cloud project list --json`, `reflex cloud apps list`, `reflex cloud vmtypes --json`, and `reflex cloud regions --json`. Re-run the guarded deployment script before each deployment; it checks the current account, project quota, empty app slot, and exact `c1m1` resources. No paid machine, upgrade, or API billing is configured.

## Local and hosted AI modes

| Function | Local Reflex app | Reflex Cloud Free mode |
|---|---|---|
| Code model | Ollama `qwen3:4b`, `num_ctx=8192` | Groq-hosted `qwen/qwen3.8-27b` (server-side API key required) |
| Embeddings | Ollama `nomic-embed-text` (768 dimensions) | Google `gemini-embedding-2`, 768 dimensions (server-side API key required) |
| Vector storage | Persistent ChromaDB | SQLite JSON vectors in `/tmp/devmentor-cloud/rag.sqlite3` |
| Keyword retrieval | BM25 | Pure-Python BM25 |
| Hybrid ranking | Reciprocal Rank Fusion | Reciprocal Rank Fusion, same `k=60` |
| Context, citations, refusal | Shared prompt and local pipeline | Shared prompt; source metadata, citation list, evidence threshold and refusal retained |
| Langfuse | Optional CallbackHandler | Disabled by default; private tracing additionally requires `LANGFUSE_PRIVATE_DATA_OPT_IN=true` |

The hosted embedding space is separate from the local Nomic space. The hosted implementation uses a small SQLite corpus and a pure-Python cosine scorer, so the Reflex Cloud process does not import Ollama or Chroma for its hosted RAG requests. Changing the hosted embedding model requires re-ingesting all hosted documents; the implementation rejects mixed embedding models. The bundled, CC0 sample documents are indexed on the first RAG query after consent. User documents are stored per workspace and are never shared across owners.

**These hosted provider calls are not verified yet.** Groq and Google credentials are not present in source or local `.env`; the AI workflows return explicit configuration/quota errors until the app owner adds `GROQ_API_KEY` and `GEMINI_API_KEY` in the Reflex app's Secrets page. Groq publishes Free-plan rate limits for Qwen3.8-27B (10 requests/minute, 100/day, 8K tokens/minute, 200K/day), while its model page also lists per-token pricing. This deployment must only use an account/provider configuration that enforces the no-cost Free plan; do not attach a billing-enabled key or enable paid usage. [Groq rate limits](https://console.groq.com/docs/rate-limits), [Qwen3.8 model pricing](https://console.groq.com/docs/model/qwen/qwen3.8-27b). Google AI Studio lists a no-cost Free tier, with submitted content eligible for use to improve Google products. [Google Gemini API pricing and data terms](https://aistudio.google.com/docs/pricing). Never add billing for these services; if free access is unavailable or the provider requires billing, keep that feature unavailable rather than silently switching to a paid service.

Qwen3 4B and Nomic remain the local defaults and continue to power the academic evaluation. The hosted model and embedding service differ, so local evaluation metrics do not establish cloud accuracy. Run the complete 15-case evaluation against the hosted app after adding the keys and before describing hosted accuracy.

## Privacy and execution

- A visible workspace notice describes hosted processing. Cloud model calls are blocked until the browser session explicitly enables hosted AI. Consent is session-scoped.
- Code/questions sent for generation go to Groq. Uploaded RAG content and RAG queries go to Google Gemini Embeddings; the free API tier may use submitted content to improve Google's products. Do not upload confidential/proprietary source.
- Static analysis and AST control-flow generation run on the Reflex server. Public-mode `Run Code` and local server-directory scans remain disabled; no arbitrary server subprocess execution is enabled.
- SQLite, uploads, workspace bindings, and hosted RAG data use `/tmp` and are **ephemeral**. Reflex Cloud does not provide persistent machine disks on this plan; treat uploads and history as disposable. Local databases and Chroma are excluded from the deployment package.
- Private Langfuse data is not traced by default. Keep `LANGFUSE_ENABLED=false` unless the account owner explicitly configures credentials and accepts private-data tracing.
- Anonymous browser workspaces provide isolation, not authentication. Anyone using the same browser profile shares its workspace.

## Setup and deploy

Use the existing Python `.venv` and the authenticated Reflex CLI. The script aborts unless it confirms the Free account/project remains eligible. It only accepts an empty slot or an existing `devmentor-ai` app in the configured project; it stops if another app would be replaced.

```bash
git switch deploy/reflex-cloud
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/prepare_reflex_cloud_env.py
bash scripts/deploy_reflex_cloud.sh
```

The helper creates `.env.reflex-cloud` with mode `0600`, a persistent signing key, and non-secret runtime settings. It refuses provider keys and unrecognized variables in that file; `.env.reflex-cloud` is ignored by Git. The deployment uses `cloud.yml` (`devmentor-ai`, project ID, `c1m1`, Singapore, and `include_db: false`) and explicitly excludes local Chroma, SQLite files, uploads, and `.env` files. After Reflex assigns the app URL, set `REFLEX_DEPLOY_URL` and `REFLEX_CORS_ALLOWED_ORIGINS` to that exact HTTPS origin in the private env file (and set `REFLEX_API_URL` to the actual public API URL only if the Reflex deployment reports a separate backend origin), then redeploy. The workspace-session middleware intentionally rejects wildcard origins.

After the first deploy reports the actual frontend URL, configure the trusted origin without displaying or changing the signing key:

```bash
.venv/bin/python scripts/prepare_reflex_cloud_env.py .env.reflex-cloud https://<actual-app-host>
bash scripts/deploy_reflex_cloud.sh
```

After the first deployment creates the app, configure its exact HTTPS frontend origin as described above, then open **Reflex Cloud → app → Secrets** and add provider credentials only if the account confirms no-cost usage:

```text
GROQ_API_KEY=<your Groq free-plan key>
GEMINI_API_KEY=<your Google AI Studio free-tier key>
```

Do not paste these values into chat, source files, `.env.reflex-cloud`, GitHub, or browser settings. Do not enable billing. If the provider console cannot guarantee free-only usage, do not add a key. Restart the app after updating secrets, then verify real generation, RAG embeddings, refusal, and app logs. The app remains usable for static analysis and CFG without AI keys; model-backed features return a clear unavailable state.

The exact deploy command is available via `bash scripts/deploy_reflex_cloud.sh`. Directly, it is `.venv/bin/reflex deploy --config cloud.yml --app-name devmentor-ai --project 2348ea38-5805-419b-bf25-a98f66aebd06 --vmtype c1m1 --region sin`, plus the script's runtime env file and explicit private-data exclusions.

## Verification status

- **Verified:** account tier and project quotas; zero deployed apps; `c1m1` size and `sin` region are currently listed; production frontend export and sanitized backend archive pass; cloud-mode app import used about 120 MiB RSS; local dependency and automated test checks pass.
- **Blocked pending account action:** the first live deploy request was rejected by Reflex with `please activate your plan to create apps`. The account API reports Free tier and available quota, but app creation remains disabled until the account's Free plan is activated in the Reflex dashboard. No app or deployment was created by the rejected request.
- **Pending after activation:** remote build, deployment URL/status, hosted runtime memory, external provider keys, hosted browser workflows, hosted RAG evaluation, and hosted Langfuse delivery.
- **Not claimed:** public code execution, persistent hosted storage, cloud accuracy parity, or an active deployment.

The local academic application remains launched on `http://127.0.0.1:3000` using the project's normal command. This deployment branch does not replace the academic branch or prior Reflex/Spaces apps.
