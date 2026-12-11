# AegisOps — Autonomous Self-Healing Infrastructure & Root-Cause Agent

AegisOps monitors live Docker containers in real time, detects unhandled exceptions and crash events, clones the offending repository into an isolated sandbox, executes a multi-agent LangGraph workflow (`Context Retriever → Debugger → Patch Writer → Sandbox Verifier → GitHub PR`), verifies patches inside ephemeral `--network=none` Docker containers, and streams every step live to a dark-mode Mission-Control React dashboard.

---

## Architecture

```text
  [demo-service container]  (aegis.monitor=true)
            │
            ▼  stdout/stderr logs + die/oom events
  [backend/watcher.py]      (100-line ring buffer, traceback regex, cooldown lock)
            │
            ▼  AgentState + WebSocket stream (/ws/stream)
  [backend/agent/graph.py]  (LangGraph StateGraph)
     1. retrieve_context    -> copies/clones repo into /tmp/aegis_sandboxes/<id>
     2. diagnose_root_cause -> structured JSON RCA (OpenAI / Anthropic / Ollama / heuristic)
     3. generate_patch      -> generates code fix + unified git diff
     4. verify_in_sandbox   -> builds temp image, runs pytest + smoke test (--network=none)
        ├── PASS            -> create_github_pr (local branch in DRY_RUN, or real GitHub PR)
        ├── FAIL (<3 tries) -> loops back to generate_patch with pytest error feedback
        └── FAIL (>=3)      -> escalate_failure alert
            │
            ▼  Real-time WebSocket updates
  [frontend/]               (React + Vite + TypeScript + Tailwind Mission Control)
```

---

## Project Structure

```text
aegisops/
├── backend/
│   ├── agent/
│   │   ├── __init__.py
│   │   ├── graph.py          # LangGraph AgentState, nodes, conditional routing
│   │   └── llm.py            # OpenAI / Anthropic / Ollama / heuristic provider
│   ├── tests/
│   │   └── test_aegisops.py  # Unit & pipeline integration tests
│   ├── config.py             # Typed environment configuration
│   ├── Dockerfile
│   ├── main.py               # FastAPI REST + WebSocket server
│   ├── models.py             # Pydantic schemas
│   ├── requirements.txt
│   ├── store.py              # Thread-safe incident & container store
│   ├── watcher.py            # Docker log streamer, crash detector, cooldown lock
│   └── ws_manager.py         # WebSocket connection manager
├── demo-service/
│   ├── tests/
│   │   └── test_app.py       # Pytest suite (includes zero-division regression test)
│   ├── app.py                # FastAPI target app with intentional ZeroDivisionError bug
│   ├── Dockerfile            # Labeled aegis.monitor=true
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   │   ├── AgentPipelineVisualizer.tsx
│   │   │   ├── ContainerHealthStrip.tsx
│   │   │   ├── DiffViewer.tsx
│   │   │   ├── IncidentInspector.tsx
│   │   │   └── IncidentList.tsx
│   │   ├── hooks/useAegisStream.ts
│   │   ├── types/aegis.ts
│   │   ├── App.tsx
│   │   ├── index.css
│   │   └── main.tsx
│   ├── Dockerfile
│   ├── nginx.conf
│   ├── package.json
│   └── vite.config.ts
├── .env.example
├── docker-compose.yml
└── README.md
```

---

## Quick Start (Docker Compose — Recommended)

### 1. Configure Environment
```bash
cp .env.example .env
```
By default, `DRY_RUN=true` and `LLM_FALLBACK_TO_HEURISTIC=true`, so the full self-healing loop runs end-to-end out of the box without requiring external OpenAI/Anthropic/GitHub credentials.

To enable a live LLM and real GitHub Pull Requests, edit `.env`:
- **OpenAI:** set `LLM_PROVIDER=openai`, `LLM_MODEL=gpt-4o-mini`, `OPENAI_API_KEY=sk-...`
- **Anthropic:** set `LLM_PROVIDER=anthropic`, `LLM_MODEL=claude-3-5-sonnet-latest`, `ANTHROPIC_API_KEY=sk-ant-...`
- **Ollama:** set `LLM_PROVIDER=ollama`, `LLM_MODEL=llama3.1`, `OLLAMA_BASE_URL=http://host.docker.internal:11434`
- **GitHub PRs:** set `DRY_RUN=false`, `GITHUB_TOKEN=ghp_...`, `GITHUB_REPO=owner/repo`, `GITHUB_BASE_BRANCH=main`

### 2. Build & Launch All Services
```bash
docker compose up --build
```
Services started:
- **Mission-Control Dashboard:** `http://localhost:5173`
- **AegisOps Backend API:** `http://localhost:8000` (`/api/health`, `/api/containers`, `/api/incidents`, `/ws/stream`)
- **Demo Target Microservice:** `http://localhost:8001` (`aegis-demo-service`)

### 3. Trigger a Live Self-Healing Demo
- Open `http://localhost:5173` in your browser.
- Confirm `aegis-demo-service` appears in the **Live Container Health Strip**.
- Click **"Trigger Test Crash"** (or run `curl -X POST http://localhost:8001/calculate -H "Content-Type: application/json" -d '{"numerator": 100, "denominator": 0, "operation": "divide"}'`).
- Watch the pipeline light up in real time:
  1. **Log Watcher** captures the live `ZeroDivisionError` traceback from `aegis-demo-service` logs.
  2. **Context Retriever** copies `/repos/demo-service` into `/tmp/aegis_sandboxes/<incident_id>`.
  3. **Debugger** produces structured Root Cause Analysis JSON.
  4. **Patch Writer** adds the zero-division guard and computes a `git diff`.
  5. **Sandbox Verifier** builds an ephemeral Docker image from the patched sandbox and runs `pytest -v` + a FastAPI `TestClient` smoke check inside an isolated `--network=none` container.
  6. **GitHub PR** commits the verified fix to `aegis/fix-<incident_id>` (local branch in `DRY_RUN=true` mode, or opens a real GitHub Pull Request when `GITHUB_TOKEN` is configured).

---

## Local Development (Without Docker Compose)

### Backend
```bash
cd backend
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

### Run Backend Tests
```bash
cd backend
pytest -v
```

### Frontend
```bash
cd frontend
npm install
npm run dev
```
