# wakeful-mcp

Ask an AI assistant about your Wakeful install: which models are awake, whether a server is ready, how much each model
was used, and why something failed, over [MCP](https://modelcontextprotocol.io). These are the tools; Wakeful serves them
itself, and this folder can also run them as a local program.

**It only reads.** No tool starts, stops, creates or changes anything.

## Set up: nothing to install

Wakeful serves MCP itself at `https://<your wakeful>/api/mcp`.

1. In the dashboard open **MCP** and create an access token. It starts with `wka_` and is shown once; the same page fills in
   the setup text and can check that the token works. (Or, on the Wakeful server, from `backend/`:
   `uv run llm-manager create-access-token --label assistant`.)
2. Add it to your assistant. For Claude Code:

   ```bash
   claude mcp add --transport http wakeful https://wakeful.example.com/api/mcp \
     --header "Authorization: Bearer wka_..."
   ```

   For clients configured with JSON:

   ```json
   {
     "mcpServers": {
       "wakeful": {
         "type": "http",
         "url": "https://wakeful.example.com/api/mcp",
         "headers": { "Authorization": "Bearer wka_..." }
       }
     }
   }
   ```

With a self-signed certificate the assistant must be told to trust it (for Claude Code: `NODE_EXTRA_CA_CERTS=/path/to/cert.pem`).

## For assistants that only run local programs

This folder is also a program that speaks MCP over stdin and stdout and asks Wakeful from your computer. It needs this
repository and [`uv`](https://docs.astral.sh/uv/):

```bash
claude mcp add wakeful \
  --env WAKEFUL_URL=https://wakeful.example.com \
  --env WAKEFUL_TOKEN=wka_... \
  -- uv run --directory /path/to/llm-manager/mcp-server wakeful-mcp
```

| Setting | |
|---|---|
| `WAKEFUL_URL` | the dashboard's address; `https` (plain `http` only for localhost) |
| `WAKEFUL_TOKEN` | an access token (`wka_...`), not an API key |
| `WAKEFUL_CA_FILE` | for a self-signed certificate: the certificate file to trust |

## Tools

| Tool | Answers |
|---|---|
| `get_status` | each model's state, who holds each GPU, recent events, prefix cache counters |
| `list_models` | registered models and their settings |
| `list_servers` | servers, whether their agent is connected, when they last passed Verify |
| `check_server` | what would stop models running on a server, and how to fix it (records nothing) |
| `get_server_load` | GPU memory, RAM, disk and load of a server right now |
| `get_usage` | requests, tokens and prefix cache hits by day, API key label and model; GPU time per model |
| `get_model_stats` | requests, errors, latency, queue wait, time to first token (after a wake and warm), tokens/sec and prefix cache hit rate per model |
| `list_events` | wakes, sleeps, swaps and failures |
| `list_requirements` | what a GPU server needs |

## What the token can see

An access token opens `/api/read` and nothing else: no people, API keys, audit trail or container logs, no model calls,
no changes. It can see model and server names, addresses, usage per key label and event text. **Whatever the assistant
reads goes to the model behind your assistant**, so connect it only to an assistant allowed to see that. Revoke a token on
the MCP page; one made by an admin also stops working when that person stops being an admin.

## Develop

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
```
