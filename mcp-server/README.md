# wakeful-mcp

Ask an AI assistant about your Wakeful install: which models are awake, whether a server is ready, how much each model
was used, and why something failed. It is an [MCP](https://modelcontextprotocol.io) server that talks over stdin and
stdout.

**It only reads.** No tool starts, stops, creates or changes anything.

## Set up

1. In the dashboard open **MCP** and create an access token. It starts with `wka_` and is shown once; the same page fills in
   the setup text below and can check that the token works.
   (Or, on the Wakeful server, from `backend/`: `uv run llm-manager create-access-token --label assistant`.)
2. Add the server to your MCP client. For Claude Code:

   ```bash
   claude mcp add wakeful \
     --env WAKEFUL_URL=https://wakeful.example.com \
     --env WAKEFUL_TOKEN=wka_... \
     -- uv run --directory /path/to/llm-manager/mcp-server wakeful-mcp
   ```

   For clients configured with JSON:

   ```json
   {
     "mcpServers": {
       "wakeful": {
         "command": "uv",
         "args": ["run", "--directory", "/path/to/llm-manager/mcp-server", "wakeful-mcp"],
         "env": { "WAKEFUL_URL": "https://wakeful.example.com", "WAKEFUL_TOKEN": "wka_..." }
       }
     }
   }
   ```

| Setting | |
|---|---|
| `WAKEFUL_URL` | the dashboard's address; `https` (plain `http` only for localhost) |
| `WAKEFUL_TOKEN` | an access token (`wka_...`), not an API key |
| `WAKEFUL_CA_FILE` | for a self-signed certificate: the certificate file to trust |

## Tools

| Tool | Answers |
|---|---|
| `get_status` | each model's state, who holds each GPU, recent events |
| `list_models` | registered models and their settings |
| `list_servers` | servers, whether their agent is connected, when they last passed Verify |
| `check_server` | what would stop models running on a server, and how to fix it (records nothing) |
| `get_server_load` | GPU memory, RAM, disk and load of a server right now |
| `get_usage` | requests and tokens by day, API key label and model |
| `get_model_stats` | requests, errors, latency and queue wait per model |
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
