# Wakeful

Models that wake when you call. One OpenAI-compatible endpoint in front of vLLM containers that share GPUs:
idle models sleep (weights move to CPU memory, the GPU is nearly empty) and wake in about a second when a request arrives.
A password-protected dashboard registers models, manages people and API keys, and shows history.

```
programs ──(API key)──┐
                      ├─> Wakeful (FastAPI, TLS) ──> vLLM containers (sleep mode, localhost)
browser ──(sign-in)───┘        └─ PostgreSQL (Docker)
```

| Folder | |
|---|---|
| `backend/` | FastAPI, Tortoise ORM, Pydantic, Aerich, uv |
| `web/` | Dashboard and landing page: React + TypeScript + Vite (built to `web/dist`, served by the backend) |
| `agent/` | Optional small service for a GPU server: lets the dashboard start, stop, create and remove its vLLM containers and show its GPU, RAM and disk (see `agent/README.md`) |
| `mcp-server/` | The read-only MCP tools: used by the backend at `/api/mcp`, and runnable as a local program |
| `scripts/` | `make-cert.sh` (self-signed certificate), `bootstrap.sh` (start model containers one at a time), `vllm-abort-sleep/` (build a vLLM 0.10.2 image whose `/sleep` aborts running requests, see Scheduling) |

## gpt-oss

The Add model form handles these for you (`web/src/lib/gptOss.ts`); they matter when you write the command yourself.

- **Image:** tool calling (`--tool-call-parser openai`) needs vLLM 0.10.2 or newer.
- **Second copy:** vLLM also downloads `original/model.safetensors` (13.8 GB for gpt-oss-20b) and never uses it. Add
  `--ignore-patterns original/model.safetensors`.
- **GPUs of 24 GB or less:** vLLM 0.10.x prepares 83 CUDA graphs for gpt-oss and runs out of memory while loading.
  Use `--max-model-len 16384 --gpu-memory-utilization 0.85 --cuda-graph-sizes 1 2 4 8` (tested on a 22 GB NVIDIA L4).
- **Tool calls:** on vLLM 0.10.2 a reply that calls a tool also repeats the arguments in `content`. Read `tool_calls` first.

## Scheduling

- **Servers:** register each machine with GPUs on the Servers page (name and GPU count), then pick a server when you add a model. A GPU is a server plus a number, so GPU 0 on two different servers are different GPUs. Models only share a GPU when they are on the same server and list the same number.
- Models that share a GPU are never awake together. A request for a sleeping model waits while the other finishes
  its running requests and sleeps, then the target wakes.
- A model is never put to sleep while it has requests running. Equal priorities take turns (turn length).
- **Priority:** when models sharing a GPU both have requests waiting, the higher number goes first. A lower-priority
  model never interrupts a higher one that is serving or served within the priority hold.
- Every model sleeps after its own idle time, whatever its priority.
- **After a restart of Wakeful (a deploy):** requests the old process was serving may still be running inside vLLM. A model
  found awake is put to sleep only if that is safe: vLLM aborts them on `/sleep` (0.17+ or the `abortsleep` image), or its
  `/metrics` show when it has stopped. If neither, it **stays awake for 15 minutes** and keeps serving; models that need
  its GPU wait (and get `503` after the queue timeout). Restarting its container frees it at once.
- **Preemption (off by default):** a running request is normally never stopped. With stopping switched on (for example after 30 s), a request that has
  waited 30 s for a model with a **lower** priority stops that model's running requests (they get `503` + `Retry-After`;
  streams end with an error event) and takes the GPU. Equal or higher priorities are never stopped. Keep it below the queue timeout.
  **Use vLLM 0.17 or newer for models that may be stopped** (or the 0.10.2 image built by `scripts/vllm-abort-sleep`, for servers whose NVIDIA driver is too old for the 0.17+ images): from 0.17 `/sleep` aborts running requests itself. Older versions free the GPU
  under a request that has not been dropped yet and the engine crashes, so Wakeful then only stops a request if it can prove afterwards that the engine is idle:
  the stopped model is put to sleep only once vLLM has provably stopped working on the cancelled request (its token counters stand still
  for 2 s; without usable counters, a 3 s pause). If it is still generating after 20 s it is left awake and the waiting request gets a `503` to retry,
  because freeing the GPU under a live request kills the vLLM engine. The History shows how it was proven.
- **Stopped requests are not lost (on by default):** a request stopped before its answer began is **held** and run again once the more important model is done, for up to the *hold time* (`resume_hold_s`, 300 s; 0 turns it off). The client just gets a slower answer, and a stream is kept alive with `: keep-alive` comments. Proxies must allow that wait (nginx: raise `proxy_read_timeout`).
- **Carry on mid-stream (optional, off):** with *Carry on answers that were already streaming*, a plain-text stream that was cut half way is continued from the text already sent (vLLM's `continue_final_message`) and spliced into one answer. The continuation is coherent, not word for word what an uninterrupted run would have said. Tool calls, structured output, reasoning, several choices, log-probabilities and a fixed seed are never carried on.
- **Hold back streams that cannot be carried on (optional, off):** with *Hold back answers that cannot be carried on*, those streams are sent only when complete, so a stop runs the whole request again and the client never sees the first try. The cost: no text until the end.
- **Crashed models:** a model whose container stops shows as down with the reason. With *Automatic restarts* above 0, Wakeful restarts the container itself that many times in a row (never one you stopped yourself; that is remembered in the database, so it also holds after Wakeful restarts).
- **Alerts:** a server's agent or a model that stays down for *Alert after* minutes is reported once in the History and the Overview, and again when it is back. Set a webhook address to also get every alert as JSON (`text`, `kind`, `message`), which works with Slack and Teams. The webhook must be a **public** address: Wakeful refuses `localhost`, private and link-local addresses (such as the cloud metadata service) when you save it and again when it sends, and it connects to the very address it checked. For a chat server that lives inside your network set `ALERT_WEBHOOK_ALLOW_PRIVATE=true`.
- **One router process only:** the process that holds a PostgreSQL advisory lock runs the scheduler; another one answers 503 until the first stops, then takes over.
- **These timings are edited in the dashboard** (admin → *Scheduling*): queue timeout, turn length, priority hold, stopping running requests, wake/sleep limits. They are saved in the database and apply at once. The `QUEUE_TIMEOUT_S`, `MIN_AWAKE_S`, `PRIORITY_HOLD_S`, `PREEMPT_AFTER_S`, … environment variables only give the starting values until someone saves the page.
- Failure to wake or a wait over the queue timeout gives `503` + `Retry-After`; unknown model `404`, not allowed `403`,
  bad key `401`, over the rate limit `429`.

Wakeful itself never touches Docker. You start vLLM containers (the dashboard builds the command and registers them), or install the optional agent on a GPU server and let the dashboard create, start, stop and remove containers there: see `agent/README.md`.

## Run

Needs Docker (PostgreSQL only), [uv](https://docs.astral.sh/uv/), Node 20+.

```bash
# 1. database (local only); choose a password
docker run -d --name llm-manager-db --restart unless-stopped \
  -e POSTGRES_USER=llm_manager -e POSTGRES_DB=llm_manager -e POSTGRES_PASSWORD='<password>' \
  -p 127.0.0.1:5432:5432 -v llm_manager_pgdata:/var/lib/postgresql/data postgres:16-alpine

# 2. settings: copy .env.example to .env and put the same password in DATABASE_URL
cp .env.example .env

# 3. backend
cd backend && uv sync
uv run aerich upgrade
uv run llm-manager create-user --username you --role admin    # first admin; nobody can sign up

# 4. dashboard
cd ../web && npm install && npm run build

# 5. start (self-signed certificate, or put your own in certs/)
cd .. && scripts/make-cert.sh <hostname>
cd backend && uv run uvicorn llm_manager.main:app_from_env --factory --host 0.0.0.0 --port 8000 \
  --ssl-keyfile ../certs/privkey.pem --ssl-certfile ../certs/fullchain.pem
```

Plain-HTTP development only: set `COOKIE_SECURE=false` and drop the two `--ssl-*` flags.

Then open `https://<host>:8000`, sign in, and use **Models → Add model**. The popup builds the `docker run` command
(sleep mode on), then registers the container. Containers start awake, so start them one at a time and put each to sleep:
`scripts/bootstrap.sh gpt-oss-20b:8025`.

Call it with any OpenAI client:

```bash
curl https://<host>:8000/v1/chat/completions -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"model": "gpt-oss-20b", "messages": [{"role": "user", "content": "Hello"}]}'
```

### Clients should retry

Some `503` answers are temporary, so programs that call Wakeful should retry them. A `503` carries a `Retry-After` header (seconds):

- a model could not wake or is down, or the wait went over `QUEUE_TIMEOUT_S`;
- the request was **stopped for a higher-priority model** and could not run again within the hold time (a request stopped before its answer began is held and run again first; a streamed answer that had already started ends with an error event unless it can be carried on or was held back).

Wait `Retry-After` seconds, then send the request again, a few times at most. A `429` (rate limit) also has `Retry-After`.
Do not retry `400`, `401`, `403` or `404`.

```python
import time, requests

def ask(payload, key, tries=4):
    for _ in range(tries):
        r = requests.post("https://<host>:8000/v1/chat/completions", json=payload,
                          headers={"Authorization": f"Bearer {key}"}, timeout=600)
        if r.status_code not in (429, 503):
            return r
        time.sleep(int(r.headers.get("Retry-After", 10)))
    return r
```

CLI (from `backend/`): `uv run llm-manager list-users | reset-password | unlock-user | create-api-key`.

## Security

- **Your GPU servers open no port to Wakeful.** The agent on each server connects *out* to Wakeful over an encrypted WebSocket
  (`wss://`), and Wakeful's calls travel back down that connection. Run Wakeful yourself and prompts and answers stay inside
  your network; Wakeful never stores them. (If someone else hosts the Wakeful you use, your prompts pass through their router.)
- No default account. argon2id passwords (12+ characters), lockout after 5 wrong attempts, per-IP sign-in limit. The sign-in
  page says at what time it can be tried again; usernames that do not exist behave the same way.
- Sessions: random token (SHA-256 stored), `__Host-` cookie that is `HttpOnly`, `Secure`, `SameSite=Strict`; CSRF header and
  same-origin check on every change; strict Content-Security-Policy, HSTS, no framing.
- API keys for programs: stored hashed, model allow-list, per-minute limit, revocable, and editable (label, models, limit; effective from the key's next request). Only admins can see them. Without `KEY_ENCRYPTION_SECRET` a key is shown once, at creation. With it, new keys are also stored **encrypted** (Fernet) so an admin can use *Show key* later; each look is audited, a revoked key's stored token is deleted, and keys made before the secret was set cannot be shown. Anyone who gets both the database and the secret can read the kept keys, and changing the secret makes them unreadable. Cookies don't work on `/v1`; keys don't work on `/api`.
- A container's own API key is stored in the database (needed to call it). It is never returned by the API, logged, or audited.
  Skip it if the container is bound to `127.0.0.1`, which the generated command does.
- Roles `admin` and `viewer`; the last admin can't be removed; every change is audited. Prompts and answers are never stored.
- vLLM's `/sleep` and `/wake_up` have no password: keep the containers on `127.0.0.1`.

## Develop

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest   # pytest starts a PostgreSQL in Docker
cd web && npm run lint && npm run typecheck && npm test && npm run build
cd web && npm run dev        # hot reload; needs the backend on :8000 and ALLOWED_ORIGINS=http://127.0.0.1:5173 in .env
```

Database changes: edit `backend/src/llm_manager/db/models.py`, run `uv run aerich migrate --name <what>`, commit the new file in `backend/migrations/models/`.
Settings are listed in `.env.example`.

## Ask an assistant (MCP)

Wakeful is a read-only MCP server at `/api/mcp`: an AI assistant can ask which models are awake, whether a server is ready
and what failed. Nothing to install: it needs the address and an **access token** (`wka_...`, made on the MCP page or with
`llm-manager create-access-token`) that opens only reading: no model calls, no changes, no people, keys, audit trail or
container logs. The tools live in [`mcp-server/`](mcp-server/README.md), which can also run them as a local program.

## What a GPU server needs

See [`docs/REQUIREMENTS.md`](docs/REQUIREMENTS.md): GPUs, NVIDIA driver 570 or newer, Docker with the NVIDIA runtime, enough RAM
for sleeping models, free disk for the model cache, a way out to Hugging Face, and no inbound ports. On the Servers page,
**Verify** checks a connected server against that list and says what to fix. The page and the checks read the same list in
`backend/src/llm_manager/core/requirements.py`; a test fails if the document is out of date.

## How many models fit

[`docs/CAPACITY.md`](docs/CAPACITY.md) has the two checks (GPU memory for each model, server RAM for all of them) and
the measurements behind them. The **Will it fit?** page runs them for a Hugging Face model against a server that has
an agent, without starting anything. What it can and cannot tell:
[`docs/ESTIMATOR-PLAN.md`](docs/ESTIMATOR-PLAN.md).

## Not built yet

- Single sign-on (people sign in with a password; there is no SAML or OIDC).
- Exporting the audit trail (it can be read in the dashboard, not downloaded).
- Plans, invoices and self-service sign-up (there is no billing).
- Placing a model on a server automatically: you choose the server for each model.
- Running two routers at once: one process is active and a second waits and takes over if it stops, but they do not share the load.

## Not verified on real hardware yet

Sleep mode with tensor parallelism 2 and Blackwell (RTX 5060 Ti) GPUs; Qwen3-VL-8B (needs a newer vLLM image).
GPU memory share and sleeping RAM have been measured on one L4 only (see [`docs/CAPACITY.md`](docs/CAPACITY.md)).

## Notes

Fonts are self-hosted via `@fontsource`. The front page may be listed by search engines; sign-in and the dashboard are
marked `noindex`. To keep a private install out of search entirely, build the web app with `VITE_PRIVATE=true`.

The code is proprietary: all rights reserved (see `LICENSE`).
