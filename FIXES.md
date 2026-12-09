# Wakeful: fixes and launch list

The one list of what is left before Wakeful is production ready and launched publicly.
Tick an item when it is done and move it to **Done** with the date and commit.

Last updated: 2026-12-09.

---

## Done

- [x] **API keys can be edited, and an admin can see them again.** *Edit* changes a key's label, allowed models and
  requests-per-minute limit (effective from its next request; audited). With `KEY_ENCRYPTION_SECRET` set, new keys are
  also stored encrypted and *Show key* reveals one (each look audited; a revoked key's stored token is deleted; keys made
  before cannot be shown). Without the secret nothing is kept, as before. Migration 16; new dependency `cryptography`.
  (2026-12-09, `feature/key-edit-and-recreate`, not committed or deployed yet)
- [x] **The command a container was created with can be read afterwards**: *Command* on each container in the
  Containers dialog and *View command* on the model's Manage dialog (secrets shown as `********`).
  (2026-12-09, same branch)
- [x] **Edit and recreate a container.** The agent reads a container's settings back from Docker (its key and token stay
  on the server), the dashboard edits them with a live command preview, and the agent swaps the container: the old one is
  kept until the new one has started and is put back if it cannot. Refused while the model is busy; the model stays
  registered, and a new container API key is stored for it. The name, model, port and GPUs cannot change here.
  Needs the agent updated on each server. (2026-12-09, same branch)
- [x] **After a server restart, models that share a GPU load one at a time.** Found on ibm-l4-poc: Docker started all
  three containers at once, the 7b loaded, the 14b was still loading and gpt-oss-20b ran out of memory and Wakeful
  gave up after 2 restarts. The agent now sequences them (first started loads, goes to sleep, then the next); a
  waiting model shows "waiting for its turn". Needs the agent updated on each server. (2026-12-09, not committed or
  deployed yet)
- [x] **Limits page**: a public `/limits` page ("What Wakeful does not do"), linked from the front page footer and
  the Requirements section. Blackwell is listed as not verified until it is tested. (2026-12-09)
- [x] **The MCP tools return the cache figures.** `get_model_stats` now has `cached_tokens`, `cache_checked_tokens` and
  `cache_hit_rate` per model (the after-wake and warm first-token times were there already); `get_status` already
  carried each model's live prefix-cache counters and `get_usage` the cached tokens per key and model. Tool
  descriptions and the MCP README updated. (2026-12-09, not committed or deployed yet)
- [x] A nested popup no longer closes the popup under it (Logs, Command, Edit inside Containers). (2026-12-09)
- [x] **An awake model that crashes is now noticed.** Wakeful checks each awake model every 5 s, and at once when a
  request to it fails (no connection, or 502/503/504 from a proxy in front of it). After three missed answers in a row it
  is marked down: requests get a clean 503, its GPU time stops, and the alert and automatic restarts follow as for any
  down model. A model wrongly marked down while it was serving is never put to sleep under its running requests.
  (2026-12-08, 9909418, not deployed yet)
- [x] **A container that is still loading keeps its GPU.** Starting, restarting or creating a container first puts
  the models awake on its GPUs to sleep (and refuses while one of them is busy). Until it has loaded, the models
  that share its GPU stay asleep, so vLLM does not run out of memory while loading. Automatic restarts do the same.
  The Overview shows the loading model as holding its GPU. (2026-12-08, 9909418)
- [x] **Chart time labels sit under their own bars** on the Overview and Usage charts. (2026-12-08, 9909418)
- [x] **The Add model stepper no longer ticks a step that needs a fix.** A step that a later step broke (for example
  `--served-model-name` on Advanced clashing with another model) shows a red "!". (2026-12-08, 9909418)

---

## Next up

- [ ] **gpt-oss-20b on ops-local-2 fails often**: 235 of 485 requests got 400 or above in the 24 hours up to
  2026-12-08 morning, and 44 were turned away. Find out which status codes they are (client mistakes or real failures).

---

## Planned (from the status list)

- [ ] **Per-key priority** (`feature/key-priority`, 686fc68; its migration must become 17: 15 is
  cached tokens, 16 is the stored API key token).
  *Remind Sanjay once the other items on this list are done.*
- [ ] **Will it fit?** page: deployed, but needs many changes. To be discussed.
- [ ] **Billing**: on hold, plans exist (per token vs awake GPU time, currency, rate, cost display, CSV export,
  GPU time per server and per key).
  - [ ] **Per-request pricing** (discussed 2026-12-08, on hold). Preferred shape: a **fixed price per request for
    each model**, with guardrails:
    - A size cap per request (prompt tokens and `max_tokens`), enforced by Wakeful, so one request cannot cost more
      than the price covers. Optional size tiers (for example up to 2k tokens = 1 request, 8k = 2, more = 4).
    - An internal **GPU-share meter**: each moment a model is busy is split equally between the requests running
      then (times its GPUs). Gives the real cost of each request and API key, even on shared models, and adds up
      exactly to the busy GPU time already measured. Customers see the fixed price; we see the real cost.
    - Price per request = average GPU-seconds per request × cost per GPU-second × (1 + margin). Needs a GPU-hour
      cost per server and a margin from the business side. Measured averages (7 days to 2026-12-08): gpt-oss-20b
      ≈ 45 GPU-s, qwen3-vl-8b ≈ 7.6 GPU-s per request.
    - To decide: who pays wake time and the idle time before sleep (82% of awake GPU time in the 7 days; suggestion:
      in the GPU-hour price, plus a shorter `sleeps_after_s`); no charge for 5xx, 503 and timeouts; a request stopped
      for a higher priority pays only for the run that answered; equal split or weighted by tokens.
    - Needs the next free migration (15 is cached tokens, 16 is the stored API key token, 17 is per-key priority).
- v1 launch items:
  - [ ] Run the benchmark again, with and without Wakeful.
  - [ ] Public demo (Sanjay checks).
  - [ ] Limits page (see *Next up*).
  - [ ] Test that a standby process takes over, on real PostgreSQL.
  - [ ] Customers/orgs with their own keys, quotas and metering (later).
- [ ] **Hardware on opslocal** (later; the company's ops team): swap the two cards (GPU1 fell off the bus twice),
  read the PSU wattage, consider a BIOS update.
- [ ] **Security housekeeping**: revoke the keys pasted in chat (Wakeful API key, Hugging Face token, vLLM key,
  the read token from 2026-12-04), issue a new agent connect token, remove the GitHub token on ops-local-2.
- [ ] **Replicas and scale-out** (discussed 2026-12-08). Today one model name = one container. Plan: one public name
  backed by several copies on different GPUs/servers. Route to the awake copy with the fewest running requests; wake
  another copy when the awake one is busy past a limit (scale out in ~1–2 s, since copies sleep in RAM); idle copies
  sleep as today; a down copy's traffic moves to the others (failover); GPU time and usage per copy rolled up per
  model; "Add replica" in the UI. Include **sticky routing** from the start (requests that begin the same way go to
  the same copy, so its prefix cache is reused). Reference design: llm-d Fast Model Actuation (cap on sleeping copies
  per GPU with least-recently-used eviction; scale on queue pressure). Limits: each copy needs its own RAM
  (2 × weights + 3 GiB) and the weights on its server's disk. About a week of work.
- [ ] **LMCache (keep the KV cache in CPU RAM)** (discussed 2026-12-08). See *LMCache plan* below.
- [ ] **Scheduling note for ops-local-2**: gpt-oss-20b (GPUs 0+1, priority 5) and qwen2.5-7b (GPU 0, priority 0)
  share GPU 0, so only one is awake at a time. Equal priorities take turns (`min_awake_s`, 10 s default); with today's
  priorities qwen2.5-7b gets no turn while gpt-oss-20b stays busy and times out after `queue_timeout_s` (120 s). If
  both get steady traffic, give them separate GPUs (gpt-oss-20b on GPU 1 alone if *Will it fit?* says it fits).
- [ ] **Not yet verified on hardware** (on hold): two-GPU test of the 0.10.2 image, sleep with tensor parallel 2,
  Blackwell GPUs.

---

## R&D (from Rangaprasad, 2026-12-02)

- [ ] **AMD / ROCm support.** Five of the seven GPU clouds on his list offer AMD (TensorWave and Hot Aisle only AMD).
  vLLM sleep mode works on ROCm in releases after 0.11 (ROCm 7 or newer recommended). Needed: the agent reads AMD
  GPUs (`amd-smi`) and passes them to Docker (`/dev/kfd`, `/dev/dri`); a ROCm vLLM image; repeat the L4 tests on a
  rented AMD GPU (wake/sleep time, RAM while asleep, requests stopped on sleep); AMD GPUs in *Will it fit?*.
- [ ] **NVIDIA Run:ai comparison and positioning** (github.com/dsx-ai-factory/run-ai, open source, Apache-2.0).
  Its GPU memory swap does what our sleep mode does, but needs Kubernetes and is built for large clusters. Write down
  where Wakeful differs (no Kubernetes, one-command install, OpenAI-compatible gateway with keys, usage and GPU time)
  and study its KAI scheduler (fair share, quotas) for per-key priority and customers/orgs.
  Also compare: **llm-d Fast Model Actuation** (Kubernetes; wakes sleeping vLLM copies to scale out, the same idea as
  our replicas plan; incubating, v0.6.1 June 2026), **vLLM Production Stack** (Kubernetes; sleep-aware router and KEDA
  autoscaling, not joined up), **NVIDIA Dynamo** (Kubernetes; planner autoscaling with full cold starts), **Modal**
  (their cloud only; sleep then GPU snapshot, ~5–12 s cold starts). None of them runs on plain Docker GPU servers.

---

## LMCache plan (discussed 2026-12-08)

The KV cache is a speed cache, not the conversation (clients send the whole history each time). Today it is thrown
away on every sleep (level 1 keeps only the weights) and on a crash, so the first request after a wake re-reads its
whole prompt. LMCache, a vLLM add-on, keeps KV data in CPU RAM (and optionally on disk) outside the GPU.

- [ ] **Step 0, measure (no risk, in Wakeful).** Built 2026-12-08 on `feature/prefix-cache-stats`, not deployed:
  - Live page: each model's prefix cache hit rate since its container started (vLLM's own counters, read once a
    minute while awake).
  - Every answer's cached prompt tokens are stored (`cached_tokens`, migration 15) when its container runs with
    `--enable-prompt-tokens-details`, which Wakeful now adds to every new container. Usage page: cache hits per key
    and model, with reads and writes; Overview: cache hits per model.
  - Overview: the model's own time to first token right after a wake (empty cache) against when it was awake.
  - Checked in the vLLM 0.10.2 source: the flag exists, and answers leave `cached_tokens` out when it is 0.
    Wakeful learns per model that its container reports the figure (first answer with one; forgotten
    when the model goes down) and then counts a missing figure as 0. The flag may also sit in a model's
    extra arguments (harmless twice), so it can be tried on today's agent.
  - Checked on the L4 POC (qwen2.5-7b-poc, patched 0.10.x image, 2026-12-09): all four checks pass. A new prompt
    leaves `cached_tokens` out, a repeat reports 2832 of 2843 tokens cached (also when streamed), a short new prompt
    leaves it out again.
  - Flag added by hand on 2026-12-09 to qwen3-vl-8b (ops-local-1, vLLM 0.11.0), qwen2.5-7b and gpt-oss-20b
    (ops-local-2, 0.10.1). Still to do: the two other L4 POC models (gpt-oss-20b-poc, qwen2.5-14b-poc, via Edit and
    recreate); then read the numbers after a few days of traffic (around 2026-12-12).
  - Secrets pasted in chat during this work (the HF token and the vLLM keys of the three production containers, and
    the cache-check test key) must be rotated; update each model's key in Wakeful at the same time.
    If repeated prefixes are rare or the after-wake penalty is small, stop here.
- [ ] **Step 1, lab test on the L4 POC box (never on the production GPUs).** Build our vLLM 0.10.2 image with LMCache
  in-process (`LMCacheConnectorV1`, CPU cache of a few GB). Check: GPU memory while asleep stays ~1.3 GB (an LMCache
  buffer the sleep does not free would break the neighbour's wake); the cache survives sleep/wake (time to first token
  for a repeated long prompt after a wake, with and without); stopping requests on sleep still works (our patch);
  tool calling and outputs unchanged; RAM use; whether a disk cache survives a container restart.
  Unknowns to settle: which LMCache release matches vLLM 0.10.x and its torch/CUDA; no official LMCache + sleep mode
  documentation was found.
- [ ] **Step 2, in Wakeful (only if step 1 passes).** A per-model setting "KV cache in RAM (GB)" that adds the
  connector flags and LMCache settings to the container; *Will it fit?* adds that RAM to its estimate (it competes
  with the RAM sleeping models need); cache hit rate on the Overview; a line on the limits page.
- [ ] **Later, with replicas:** a shared LMCache server so copies of one model reuse each other's cache. Needs a newer
  vLLM, which driver 570 blocks today (0.17+).

---

## Hard blockers for a public launch

- [ ] **Multi-tenancy.** Today it is one organisation: every admin sees every server, model, key and log. Needed:
  orgs (customers) with their own servers, models, keys, users and audit trail; enrollment tokens that belong to an org.
- [ ] **Billing and quotas.** The only limit is requests per minute. Needed: token budgets or spend caps, GPU time per
  customer, invoices and payments.
- [ ] **Self-service.** No sign-up, no email, no "forgot password" (password resets are CLI only), no SSO (SAML/OIDC).
- [ ] **More than one process.** Agent connections live in memory, so a second process only stands by. Needed:
  shared state so two processes can share the load, and a tested takeover.

---

## Security hardening

- [ ] Flow control on the agent WebSocket (one slow connection must not hold up others or fill memory).
- [ ] Rate limit wrong enrollment tokens on `/api/agent/connect`.
- [ ] Store the call-in agent's token hashed or encrypted (it is plain text in the database today).
- [ ] A penetration test or external security review.
- [ ] Hosted Wakeful: prompts pass through our router. The "we never store prompts" promise needs a privacy policy
  and a data processing agreement (see *Legal and commercial*).

---

## Operations

- [ ] CI: run ruff, mypy, pytest, eslint, tsc, vitest and the build on every push (there is no `.github` today).
- [ ] Metrics for Prometheus from Wakeful itself (`/metrics`), plus an external uptime check and a status page.
- [ ] PostgreSQL backups, written down, with a restore that has been tried.
- [ ] A staging environment (the L4 POC box is used for this today).
- [ ] Deploy script waits for `/healthz` before it reports success.

---

## Product limits to state publicly (later)

- [ ] vLLM and NVIDIA only. The patched 0.10.x image is needed until servers' drivers can run vLLM 0.17 or newer.
- [ ] CPU RAM is the real capacity limit: a sleeping model needs about 2 × its weights + 3 GiB of RAM, even while awake.
- [ ] Measured on one L4 and a few consumer GPUs only; larger models, tensor parallel 2 and Blackwell are not verified.
- [ ] Each model is placed on a server by hand: no automatic placement, no replicas, no autoscaling.

---

## Legal and commercial

- [ ] Terms of service.
- [ ] Privacy policy.
- [ ] Data processing agreement (for customers whose prompts pass through a hosted Wakeful).
- [ ] SLA, if one is offered.
- [ ] Pricing page.
- The licence is proprietary (all rights reserved): nothing to do.
