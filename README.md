# DTC Copilot

**A production-grade diagnostic AI agent for automotive trouble codes (DTC), engineered to
showcase full-stack LLMOps: agentic RAG, an MCP server, and complete observability - metrics,
logs and traces - running on real Kubernetes (or, just as portably, on plain Docker Compose).**

[![CI](https://github.com/OWNER/dtc-copilot/actions/workflows/ci.yaml/badge.svg)](https://github.com/OWNER/dtc-copilot/actions/workflows/ci.yaml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![Kubernetes](https://img.shields.io/badge/Kubernetes-k3d%20%7C%20AKS-326ce5?logo=kubernetes&logoColor=white)](docs/build-plan.md)
[![Docker Compose ready](https://img.shields.io/badge/Docker%20Compose-ready-2496ED?logo=docker&logoColor=white)](deploy/docker-compose/docker-compose.yml)

> Replace `OWNER` in the badge URL above with your GitHub username/org once this repo is pushed.

---

**The agent itself is intentionally simple** - it answers questions about OBD-II Diagnostic
Trouble Codes and explains synthetic vehicle log fragments. **The engineering around it is the
actual point of this repository**: every request is measured, traced and logged the way a real
production LLM service would be, the whole stack ships as versioned infrastructure-as-code, and
the same container image runs unmodified on a laptop, on Docker Compose, or on Kubernetes.

Concretely, that means:

- A **Prometheus metric that tracks answer quality**, not just system health - a
  `hallucination_flag` that fires whenever the model cites a DTC code absent from its own
  knowledge base, visible on a Grafana dashboard next to latency and cost.
- A **real MCP (Model Context Protocol) server**, so the same three diagnostic tools the agent
  uses internally are directly callable by Claude Code, Claude Desktop, or any other MCP client.
- **Two fully working deployment paths** - a local Kubernetes cluster (k3d + Helm +
  kube-prometheus-stack) and a Kubernetes-free Docker Compose stack - both provisioning the
  *exact same* Grafana dashboard JSON, proving the portability claim rather than just asserting it.
- **Clean architecture underneath**: Pydantic models as the contract between every layer,
  dependency-injected FastAPI routes (so tests never need a live LLM or Qdrant), and tool
  factories in `app/agent.py` that know nothing about FastAPI, Agno's run loop, or MCP - the same
  plain functions power all three front doors above.

---

## Table of contents

- [What this is](#what-this-is)
- [Architecture at a glance](#architecture-at-a-glance)
- [How the RAG pipeline works](#how-the-rag-pipeline-works)
- [The MCP server](#the-mcp-server)
- [Prerequisites](#prerequisites)
- [Getting started from zero (local, no containers)](#getting-started-from-zero-local-no-containers)
- [Observability: two ways to run the full stack](#observability-two-ways-to-run-the-full-stack)
  - [Option A - Docker Compose (no Kubernetes)](#option-a--docker-compose-no-kubernetes)
  - [Option B - Kubernetes (k3d + Helm)](#option-b--kubernetes-k3d--helm)
- [Testing, linting and CI](#testing-linting-and-ci)
- [Repository layout](#repository-layout)
- [Data sources & license](#data-sources--license)
- [Disclaimer](#disclaimer)
- [Roadmap](#roadmap-post-mvp)
- [License](#license)

## What this is

DTC Copilot answers natural-language questions about generic OBD-II Diagnostic Trouble Codes
(e.g. *"What does P0301 mean and how do I diagnose it?"*) and explains synthetic DTC log
fragments (*"Explain this log"*). It's built with [Agno](https://agno.com) on top of FastAPI, and
exposed through three front doors that all share the same underlying tools:

| Front door | Use it for |
|---|---|
| `POST /query` | The graded/observed contract: one question in, one fully-instrumented answer out. |
| The web chat UI at `/app` | A human-friendly wrapper around `/query`, showing the badges and cost/latency numbers live. |
| The MCP server at `/mcp` | Programmatic tool access for an AI agent client (Claude Code, Claude Desktop, ...). |

## Architecture at a glance

See [`docs/architecture.md`](docs/architecture.md) for the full write-up; in short:

```text
client ──POST /query──► FastAPI + Agno Agent ──► Qdrant (retrieval)
                              │                        │
                              ├──► Groq / Gemini / OpenAI / Ollama (LLM, configurable)
                              │
                              └──► /metrics (Prometheus) · structlog JSON · OTel spans
```

A deterministic retrieval step (embed the question, search Qdrant) always runs first; the Agno
agent then answers using that context and may call the same tools again for follow-ups. Every
phase - retrieval, LLM call, postprocess (hallucination check) - is its own OpenTelemetry span
and its own Prometheus histogram/counter, so a slow or wrong answer is always attributable to a
specific stage.

## How the RAG pipeline works

The knowledge base is a single CSV, `data/dtc_codes.csv` - one row per DTC code, with both
factual fields (`code`, `description`, `system`) and original enrichment (`subsystem`,
`typical_symptoms`, `common_causes`, `diagnostic_steps`, `severity`). See
[`docs/data-spec.md`](docs/data-spec.md) for the exact schema and data provenance.

**Ingestion** (`app/rag.py`, `KnowledgeBase.ingest()`) does three things:

1. Reads every row of the CSV into a `DTCInfo` Pydantic model.
2. Builds one embedding text per code - `code | description | subsystem | typical_symptoms | common_causes | diagnostic_steps`
   - using a local [fastembed](https://github.com/qdrant/fastembed) model
   (`BAAI/bge-small-en-v1.5`, 384 dimensions, runs on CPU, no network call, no API cost).
3. Upserts each embedding into a Qdrant collection (`dtc` by default), with a **stable point ID
   derived from the code itself** (`uuid5` of the code string). This is what makes ingestion
   **idempotent**: re-running it after editing the CSV overwrites existing points instead of
   duplicating them - safe to run as often as you like, including automatically on every
   `helm upgrade` (see the seed Job in the Kubernetes section below).

**Retrieval** at query time (`KnowledgeBase.search()`) embeds the user's question with the same
model and does a cosine-similarity search against that collection, returning the top-`k`
(`RETRIEVAL_TOP_K`, default 5) matches - these become the grounding context handed to the LLM,
and `retrieval_hits` in the API response / `dtc_retrieval_hits` metric.

Exact-code lookups (`lookup_dtc`, and the hallucination check that verifies a cited code is
"known") **don't** touch Qdrant at all - the CSV is small enough to keep fully in memory, so a
`lookup_dtc("P0301")` is an in-process dict lookup, not a vector search. Only the free-text,
symptom-based `search_symptoms` path is a real embedding + Qdrant round trip.

### Updating the data and re-running ingestion

If you edit `data/dtc_codes.csv` (add codes, fix a description, enrich more rows), re-embed it
with whichever path you're running:

```bash
# Local dev (uv, no containers)
uv run python -m app.rag --ingest

# Docker Compose
make compose-seed

# Kubernetes (re-trigger the same Job the Helm hook already ran once on install/upgrade)
make seed
```

All three call the exact same code path (`KnowledgeBase.ingest()`), so behavior is identical
regardless of where it runs. There is no need to drop and recreate the Qdrant collection first -
idempotent upserts handle it.

## The MCP server

[MCP (Model Context Protocol)](https://modelcontextprotocol.io) is a standard way for an AI
client (an IDE agent, a desktop assistant, your own script) to discover and call **tools** exposed
by a server, over JSON-RPC. DTC Copilot exposes exactly the same three tools the agent itself
uses internally - implemented once, in `app/agent.py`, and mounted as both Agno agent tools and
MCP tools (`app/main.py`) so there's a single source of truth for their behavior:

| Tool | Signature | What it does |
|---|---|---|
| `lookup_dtc` | `(code: str) -> DTCInfo` | Exact lookup of one code in the knowledge base. |
| `search_symptoms` | `(query: str, top_k: int = 5) -> list[DTCInfo]` | Semantic search by symptom/free text. |
| `explain_log` | `(log: str) -> LogExplanation` | Extracts codes from a raw log fragment and explains each one. |

The server speaks the MCP **Streamable HTTP** transport at `POST http://localhost:8000/mcp` (no
separate process, no stdio - it's mounted directly on the same FastAPI app as everything else).

### Connect it to Claude Code

```bash
claude mcp add --transport http dtc-copilot http://localhost:8000/mcp
claude mcp list          # confirm it shows up and connects
```

Once added, ask Claude Code something that needs a tool (*"use the dtc-copilot MCP server to
look up P0301"*) and it will call `lookup_dtc` directly - no HTTP client code needed on your side.

### Connect it to Claude Desktop

Claude Desktop's remote/HTTP MCP connectors are added from **Settings → Connectors → Add custom
connector**, pasting `http://localhost:8000/mcp` as the URL. (This UI has moved around across
Claude Desktop versions; if you don't see it, check Anthropic's current MCP documentation for
your installed version.)

### Connect it to Ollama

This needs an important clarification: **Ollama by itself is just a model runtime - a chat
completions API - it is not an MCP client.** MCP tool-calling requires a client on top that
knows how to (a) ask a server for its tool list, (b) hand that list to the model, and (c) execute
whatever tool call the model asks for. Nothing about Ollama does that on its own.

You have two honest options if you want a local, free model in this loop:

1. **Skip MCP entirely and use our own agent.** Set `LLM_PROVIDER=ollama` in `.env` (see
   [Prerequisites](#prerequisites)) - Agno's `Agent` already does tool-discovery and tool-calling
   against `lookup_dtc` / `search_symptoms` / `explain_log` natively, using your local Ollama
   model as the reasoning engine. This is the simplest way to get "local model + these tools"
   working end to end, and it's exactly what `POST /query` does when configured this way.
2. **Use a third-party MCP-client that supports Ollama as its backend**, if you specifically need
   the MCP protocol (e.g. to reuse the same server from multiple heterogeneous clients). Several
   community projects exist for this; evaluate them independently - none is bundled here, and we
   can't vouch for one we haven't audited.

### Poking at it directly (no client at all)

MCP is just JSON-RPC over HTTP, so `curl` works fine for a sanity check:

```bash
# 1. Initialize a session (capture the returned Mcp-Session-Id header)
curl -si http://localhost:8000/mcp \
  -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"curl","version":"1.0"}}}'

# 2. List tools (replace SESSION with the Mcp-Session-Id value from step 1)
curl -s http://localhost:8000/mcp \
  -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" \
  -H "Mcp-Session-Id: SESSION" \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/list"}'

# 3. Call one
curl -s http://localhost:8000/mcp \
  -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" \
  -H "Mcp-Session-Id: SESSION" \
  -d '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"lookup_dtc","arguments":{"code":"P0301"}}}'
```

## Prerequisites

| Tool | Needed for | Windows install | Check |
|---|---|---|---|
| **Python 3.12** | running the app | `uv` downloads it automatically (see below) | `python --version` |
| **[uv](https://docs.astral.sh/uv/getting-started/installation/)** | dependency management | `winget install astral-sh.uv` | `uv --version` |
| **Docker Desktop** | Qdrant, the app image, Compose, k3d (k3d runs *on* Docker) | [docker.com](https://www.docker.com/products/docker-desktop/) | `docker --version` |
| **k3d** | local Kubernetes cluster (Observability Option B only) | `winget install k3d.k3d` | `k3d version` |
| **kubectl** | talk to the cluster (Option B only) | `winget install Kubernetes.kubectl` | `kubectl version --client` |
| **Helm** | install the app + kube-prometheus-stack (Option B only) | `winget install Helm.Helm` | `helm version` |
| **GNU Make** | every `make ...` shortcut in this guide (optional - you can always run the underlying command directly) | `winget install ezwinports.make` | `make --version` |
| **git** | clone the repo | usually already installed | `git --version` |

> Restart your terminal after a `winget install` so the updated `PATH` takes effect.

You'll also need an LLM API key (or a running local Ollama). Pick a provider:

| `LLM_PROVIDER` | Where to get a key | Cost |
|---|---|---|
| `groq` (project default) | [console.groq.com](https://console.groq.com) | Free tier |
| `gemini` | [aistudio.google.com](https://aistudio.google.com/apikey) | Free tier |
| `openai` | [platform.openai.com](https://platform.openai.com/api-keys) | Billed per use |
| `ollama` | nothing - `ollama pull llama3.1` then `ollama serve` | Free (your compute) |

Retrieval never touches the LLM provider and is always free, regardless of which one you pick -
it's 100% local via `fastembed`.

## Getting started from zero (local, no containers)

The fastest path to "I asked it a question and got an answer" - no Docker Compose, no Kubernetes.

```bash
git clone https://github.com/OWNER/dtc-copilot.git
cd dtc-copilot

uv sync --group dev                                  # installs Python 3.12 + all dependencies into .venv/
docker run -d --name dtc-qdrant -p 6333:6333 qdrant/qdrant   # the vector store

cp .env.example .env                                 # Windows (cmd): copy .env.example .env
# edit .env: set LLM_PROVIDER, LLM_MODEL_ID, LLM_API_KEY (see the provider table above)

uv run python -m app.rag --ingest                     # embed data/dtc_codes.csv into Qdrant
uv run uvicorn app.main:app --reload --port 8000      # leave this running in its own terminal
```

Then open **<http://localhost:8000/app>** - the demo chat UI (adapted from the one already in
`web_app/`), talking directly to the `POST /query` contract:

1. Type a question, e.g. *"What does P0301 mean and how do I diagnose it?"*, press **Enter**.
2. The answer renders as Markdown. Underneath it: a **badge per DTC code** mentioned in the
   answer (green = grounded in the knowledge base, orange ⚠ = not found - a real hallucination
   signal, not decoration), and a footer with **latency, retrieval hits, tokens, estimated cost**.
3. Click **"+ Attach a DTC log fragment"** to test `explain_log` - paste a fragment (generate one
   with `uv run python data/generate_logs.py --count 5 --seed 1 --format jsonl`), then ask
   *"Explain this log"*.
4. **"+ New chat"** clears the browser view (there's no server-side session - `/query` is
   stateless by design).

![DTC Copilot chat UI answering "What does P0301 mean and how do I diagnose it?", with a green P0301 badge (grounded, not a hallucination) and a footer showing latency, retrieval hits, token usage and estimated cost](docs/screenshots/web-app-chat.png)

*Real run against `gpt-4o-mini`: grounded answer, `P0301` badge in green (found in the knowledge
base), 5 retrieval hits, 792+194 tokens, ~€0.0002 estimated cost - all visible in the same
request that also updated `/metrics`.*

Or skip the UI entirely:

```bash
curl -X POST http://localhost:8000/query -H "Content-Type: application/json" \
  -d '{"question": "What does P0301 mean and how do I diagnose it?", "log": null}'
```

Other endpoints on the same port: `GET /health` (liveness/readiness), `GET /metrics` (Prometheus
text format), `POST /mcp` (the MCP server, see above), `GET /docs` (interactive Swagger UI).

**Run the tests / linters:** `make test` (pytest, including a real Qdrant integration test if
it's reachable) and `make lint` (ruff + mypy) - the same checks CI runs.

### Troubleshooting

- **`Application startup failed` mentioning fastembed/Hugging Face** - needs internet the very
  first time (to download the ~130MB embedding model); cached and fully offline afterwards.
- **`invalid_api_key` in the answer** - check `LLM_API_KEY` matches `LLM_PROVIDER` in `.env`, and
  that you restarted the server after editing it.
- **`Connection refused` to `localhost:6333`** - Qdrant isn't running; `docker start dtc-qdrant`.
- **Port 8000 already in use** - something else is bound to it (check `docker ps`!); either free
  it or run on another port: `uv run uvicorn app.main:app --port 8010`.

## Observability: two ways to run the full stack

Metrics, logs and traces are described in full in
[`docs/observability.md`](docs/observability.md). There are two independent ways to see them
wired up end to end - pick whichever fits: **Compose is lighter and faster to start; Kubernetes
is what the "deploys like production" claim is actually about.** Both provision the *same*
Grafana dashboard JSON (`deploy/dashboards/llmops-overview.json`) unmodified, which is the point:
the app doesn't know or care which one it's running under.

### Option A - Docker Compose (no Kubernetes)

**Yes, the observability stack is fully containerizable without Kubernetes** - `deploy/docker-compose/`
runs the app, Qdrant, Prometheus and Grafana as four plain containers on one Docker network, using
the same Dockerfile and the same dashboard JSON as the Kubernetes path.

```bash
make compose-up      # builds the image, starts qdrant + dtc-copilot + prometheus + grafana
make compose-seed    # embeds data/dtc_codes.csv into the compose Qdrant (idempotent)
```

Then:

| Service | URL | Credentials |
|---|---|---|
| App | <http://localhost:8000> | - |
| Prometheus | <http://localhost:9090> | - |
| Grafana | <http://localhost:3000> | `admin` / `admin` (local-only demo default, see `docker-compose.yml`) |

Open Grafana → **Dashboards → LLMOps Overview** - provisioned automatically from
`deploy/dashboards/llmops-overview.json` via Grafana's file provisioning (no manual import), with
a Prometheus datasource pointed at `http://prometheus:9090` (the compose service name).

If any of those ports are already taken on your machine, override them without editing the file:

```bash
APP_HOST_PORT=8010 GRAFANA_HOST_PORT=3010 PROMETHEUS_HOST_PORT=9091 QDRANT_HOST_PORT=6343 \
  docker compose -f deploy/docker-compose/docker-compose.yml up -d --build
```

Useful commands:

```bash
make compose-logs           # tail the app's structured JSON logs
make compose-down           # stop everything (keeps the Qdrant volume)
make compose-down ARGS=-v   # stop everything AND wipe Qdrant's data
```

This whole path was built and verified end to end while writing this README: image built, all
four containers healthy, KB ingested (89 codes), a real `/query` answered through `gpt-4o-mini`,
the `dtc-copilot` Prometheus target `up`, and both the datasource and the LLMOps Overview
dashboard auto-provisioned in Grafana.

### Option B - Kubernetes (k3d + Helm)

This is the path that actually demonstrates "runs like a real Kubernetes service": a Helm chart
(Deployment, Service, ConfigMap, Secret, ServiceMonitor, HPA, a post-install ingest Job) installed
next to `kube-prometheus-stack` (Prometheus + Grafana + Alertmanager) and Qdrant, all in a local
k3d cluster.

**1. Install the tools** (see [Prerequisites](#prerequisites)), then create the cluster and build/import the image:

```bash
make up                              # create the k3d cluster -- `kubectl get nodes` should show 2 Ready nodes
docker build -t dtc-copilot:local .  # or: make build IMAGE=dtc-copilot:local
k3d image import dtc-copilot:local -c dtc-copilot
```

**2. Deploy everything:**

```bash
make deploy IMAGE=dtc-copilot:local
```

This installs `kube-prometheus-stack`, Qdrant, the Grafana dashboard ConfigMap, and `dtc-copilot`
itself (which also runs the KB-ingest Job automatically as a Helm hook). Then point the running
release at your real LLM key:

```bash
helm upgrade dtc-copilot ./helm/dtc-copilot -n dtc-copilot --reuse-values \
  --set config.llmProvider=openai --set config.llmModelId=gpt-4o-mini --set secret.llmApiKey=$OPENAI_API_KEY
```

Check everything is up:

```bash
kubectl -n dtc-copilot get pods
```

You should see `dtc-copilot`, `qdrant-0`, `prometheus-*`, `kube-prometheus-stack-grafana-*` and
`alertmanager-*` all `Running`, plus a `dtc-copilot-seed-*` Job showing `Completed`.

**3. Talk to the in-cluster app:**

```bash
kubectl -n dtc-copilot port-forward svc/dtc-copilot 8001:80
curl -X POST http://localhost:8001/query -H "Content-Type: application/json" \
  -d '{"question": "What does P0301 mean?", "log": null}'
```

**4. Open Prometheus:**

```bash
kubectl -n dtc-copilot port-forward svc/kube-prometheus-stack-prometheus 9090:9090
```

Open **<http://localhost:9090>** → **Status → Targets** and confirm
`serviceMonitor/dtc-copilot/dtc-copilot` is `UP` - that's Prometheus actually scraping the app.
Try the query box with `dtc_requests_total` or `rate(dtc_tokens_total[5m])` before it hits a
dashboard.

**5. Open Grafana:**

```bash
make dashboard   # kubectl port-forward svc/kube-prometheus-stack-grafana 3000:80
```

If port 3000 is already taken (as it was while writing this, by an unrelated `open-webui`
container), forward to a free port instead:
`kubectl -n dtc-copilot port-forward svc/kube-prometheus-stack-grafana 3001:80`.

Log in as `admin` - the password is generated randomly per install, fetch it with:

```bash
kubectl -n dtc-copilot get secret kube-prometheus-stack-grafana -o jsonpath="{.data.admin-password}" | base64 -d
```

Then **Dashboards → LLMOps Overview** (provisioned automatically, no manual import):

![Grafana "LLMOps Overview" dashboard populated with real data: request rate, p50/p95/p99 latency, retrieval-vs-LLM latency breakdown, €0.0016 cumulative cost, 22.7% hallucination rate (from a deliberately-fake P9999 query), token rate, and 100% tool-call success rate](docs/screenshots/grafana-llmops-overview.png)

*Real run against `gpt-4o-mini` on a live k3d cluster: 5 requests fired at the in-cluster app, one
deliberately asking about a fake `P9999` code - which is exactly why the hallucination rate panel
reads 22.7% instead of 0%. That panel is the one most dashboards don't have.*

**6. Explore Kubernetes itself** - no separate UI required, `kubectl` is the tool:

```bash
kubectl get nodes                                    # the 2-node k3d cluster
kubectl -n dtc-copilot get all                        # every Deployment/Pod/Service/Job
kubectl -n dtc-copilot logs deploy/dtc-copilot -f     # live app logs (structlog JSON)
kubectl -n dtc-copilot describe pod <name>            # why a pod isn't ready, events, etc.
```

A GUI for Kubernetes itself (optional): [Lens](https://k8slens.dev) or
`k9s` (`winget install derailed.k9s`).

**Tear down:** `make down` deletes the whole k3d cluster.

**Portability:** the same Helm chart and image are meant to work unmodified on Azure AKS (free
tier) - see the [roadmap](#roadmap-post-mvp) - no code changes, only different `values.yaml`
overrides (storage class, ingress, etc).

> **Status note:** both observability paths above were fully run and verified end to end while
> building this project - not just written and template-validated. Docker Compose: all four
> containers healthy, KB ingested, a real `/query` answered, Prometheus target `up`, dashboard
> auto-provisioned. Kubernetes: cluster created, image imported, full stack deployed via Helm,
> ingest Job completed, ServiceMonitor target `up` in Prometheus, and the Grafana dashboard above
> screenshotted from a live release answering real requests through `gpt-4o-mini`.

## Testing, linting and CI

```bash
make test    # pytest -v (34+ cases: schemas, cost, rag, agent, generate_logs, api)
make lint    # ruff check + ruff format --check + mypy app
```

`.github/workflows/ci.yaml` runs the same two commands against a real Qdrant service container
on every push/PR, then builds the Docker image (pushing to `ghcr.io` on a `v*` tag).

## Repository layout

```text
app/                     FastAPI + Agno agent + RAG + observability
  config.py, schemas.py, rag.py, agent.py, main.py
  metrics.py, cost.py, telemetry.py, logging_config.py
  static/                demo chat UI (index.html, app.js, style.css)
data/                    dtc_codes.csv (knowledge base) + generate_logs.py (synthetic logs)
tests/                   pytest suite (rag, agent, api, cost, generate_logs)
helm/dtc-copilot/        Helm chart (Deployment, Service, ConfigMap, Secret, ServiceMonitor, HPA, seed Job)
deploy/
  k3d-cluster.yaml       local Kubernetes cluster config
  observability/         kube-prometheus-stack / qdrant Helm values
  dashboards/            Grafana dashboard JSON (single source of truth, both deploy paths)
  docker-compose/        Kubernetes-free stack: app + qdrant + prometheus + grafana
docs/                    requirements, architecture, observability, data-spec, build-plan
.github/workflows/ci.yaml   lint + type-check + test + Docker build (+ ghcr push on tag)
```

## Data sources & license

- Only **generic** OBD-II codes (2nd character `0`, e.g. `P0xxx`, `U0xxx`, `B0xxx`, `C0xxx`) are
  used - publicly documented since the 1996 OBD-II standardization. No SAE J2012 / ISO 15031-6
  content, no proprietary manufacturer-specific codes.
- `subsystem`, `category`, `typical_symptoms`, `common_causes`, `diagnostic_steps` and `severity`
  in `data/dtc_codes.csv` are original enrichment written for this project.
- `data/generate_logs.py` produces entirely **synthetic** log fragments - no real vehicle data.

See [`docs/data-spec.md`](docs/data-spec.md) for the full provenance notes.

## Disclaimer

This is a **demo system over synthetic data only**. It is not a real diagnostic tool - do not use
it for actual vehicle repairs.

## Roadmap (post-MVP)

In order of impact (see [`docs/build-plan.md`](docs/build-plan.md) for details):

1. **KEDA** autoscaling on a custom Prometheus metric (e.g. in-flight requests).
2. **Loki + Tempo** fully wired into Grafana (log ↔ trace correlation via `trace_id`).
3. **Alerting** (Alertmanager): hallucination rate, cost budget, latency.
4. **ArgoCD** GitOps sync.
5. **Langfuse** self-hosted LLM-specific tracing.
6. **Load testing** (k6/locust) + dashboard screenshots under load.
7. **Azure AKS** deploy (free tier) - same Helm chart, no code changes.

## License

MIT
