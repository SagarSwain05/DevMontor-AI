# Deployment guide

This guide describes the checked-in single-node Docker Compose setup. The ARM64 image previously passed a local production smoke test; an Oracle deployment has not been performed. A separate preliminary Hugging Face edition is documented in [`huggingface_zerogpu.md`](huggingface_zerogpu.md). Review the security limits below before exposing the Docker service.

## Requirements

- Ubuntu ARM64 host with Docker Engine and the Compose plugin.
- Persistent disk for Compose volumes.
- A DNS name and HTTPS reverse proxy that supports WebSockets (the included example uses Caddy).
- Private Ollama access with `qwen3:4b` and `nomic-embed-text`, either on the host or in the optional Compose service.

Model latency and memory depend on hardware, quantization, context length and concurrency. The production template defaults inference concurrency to one. No paid model API is required for RAG.

## Configure the host

Clone the reviewed branch, then create the private production environment file:

```bash
git clone --branch rag-mini-project https://github.com/saanvi-sahoo/DevMentor-AI.git
cd DevMentor-AI
cp -n .env.production.example .env.production
python3 scripts/ensure_reflex_secret.py .env.production
chmod 600 .env.production
```

Edit `.env.production` locally. Set `REFLEX_DEPLOY_URL` and `REFLEX_API_URL` to the same public HTTPS origin, set `REFLEX_CORS_ALLOWED_ORIGINS` to the allowed browser origins, and set `REFLEX_TRUSTED_PROXY_HOPS` to the actual reverse-proxy count. Keep the persistent `REFLEX_SECRET_KEY`; never publish this file.

The app container binds to loopback on host port 3000 by default. Public firewall access should be limited to ports 80 and 443 at the reverse proxy. Do not expose SQLite, Chroma, Reflex's backend port, or Ollama to the public internet.

## Connect Ollama

Choose one private endpoint.

### Host-managed Ollama

Install Ollama on the host, ensure it is reachable from Docker, and pull the required models:

```bash
ollama pull qwen3:4b
ollama pull nomic-embed-text
```

The template uses `OLLAMA_BASE_URL=http://host.docker.internal:11434`. Verify that this address is reachable from the app container on the target Linux host before deployment.

### Optional Compose Ollama service

Set `OLLAMA_BASE_URL=http://ollama:11434` in `.env.production`. Start the profiled service and pull the models into its persistent model volume:

```bash
docker compose --env-file .env.production --profile ollama up -d ollama
docker compose --env-file .env.production --profile ollama exec ollama ollama pull qwen3:4b
docker compose --env-file .env.production --profile ollama exec ollama ollama pull nomic-embed-text
```

The Ollama port is bound to host loopback in Compose. Do not change that binding to a public interface.

## Start and verify

```bash
docker compose --env-file .env.production --profile ollama up -d --build
docker compose --env-file .env.production ps
curl -fsS http://127.0.0.1:3000/healthz
```

If using host-managed Ollama, omit `--profile ollama`. Once the app and Ollama are reachable, initialize the knowledge index from only the checked-in public sample documents:

```bash
docker compose --env-file .env.production exec devmentor python -m codementor.rag_lab.ingest
```

The health endpoint reports backend liveness; it does not guarantee model readiness. Test an actual RAG query before announcing the deployment. Configure Caddy using [`Caddyfile.example`](Caddyfile.example), replace its example hostname, and reload the service. Then verify the HTTPS home page and `/healthz` endpoint.

## Persistence, privacy and limits

Compose named volumes persist application SQLite data, audit/workspace identity records, Chroma, uploads and (when used) Ollama models. A fresh volume does not contain local developer databases or uploads. Back up the named volumes before upgrades and test restoring a backup.

Public mode disables arbitrary local code execution and local server-directory scanning. Langfuse is disabled by default. Anonymous workspace limits are process-local and are not an account system or an abuse-proof global quota. Use a trusted HTTPS/WebSocket proxy and add account authentication, centralized abuse limits, monitored backups and sandboxed execution before hosting sensitive user data at scale.

## Updates

Back up persistent volumes, review migration changes, and update using fast-forward Git pulls and normal Compose rebuilds:

```bash
git pull --ff-only origin rag-mini-project
docker compose --env-file .env.production build
docker compose --env-file .env.production up -d
docker compose --env-file .env.production ps
```

Do not copy local `.env`, databases, Chroma indexes, uploads, workspace identities, or logs into the server image or repository. The Docker build context excludes local runtime data through `.dockerignore`.
