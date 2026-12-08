# Wakeful: fixes and launch list

The one list of what is left before Wakeful is production ready and launched publicly.
Tick an item when it is done and move it to **Done** with the date and commit.

Last updated: 2026-12-08.

---

## Done

- [x] **An awake model that crashes is now noticed.** Wakeful checks each awake model every 5 s, and at once when a
  request to it fails (no connection, or 502/503/504 from a proxy in front of it). After three missed answers in a row it
  is marked down: requests get a clean 503, its GPU time stops, and the alert and automatic restarts follow as for any
  down model. A model wrongly marked down while it was serving is never put to sleep under its running requests.
  (2026-12-08, branch `fix/pending-fixes`, not committed yet)
- [x] **A container that is still loading keeps its GPU.** Starting, restarting or creating a container first puts
  the models awake on its GPUs to sleep (and refuses while one of them is busy). Until it has loaded, the models
  that share its GPU stay asleep, so vLLM does not run out of memory while loading. Automatic restarts do the same.
  The Overview shows the loading model as holding its GPU. (2026-12-08, same branch)
- [x] **Chart time labels sit under their own bars** on the Overview and Usage charts. (2026-12-08, same branch)
- [x] **The Add model stepper no longer ticks a step that needs a fix.** A step that a later step broke (for example
  `--served-model-name` on Advanced clashing with another model) shows a red "!". (2026-12-08, same branch)

---

## Next up

- [ ] **Limits page**: one public page listing what Wakeful does not do and the limits below
  (see *Product limits to state publicly*).
- [ ] **gpt-oss-20b on ops-local-2 fails often**: 235 of 485 requests got 400 or above in the 24 hours up to
  2026-12-08 morning, and 44 were turned away. Find out which status codes they are (client mistakes or real failures).

---

## Planned (from the status list)

- [ ] **Per-key priority** (`feature/key-priority`, 686fc68; its migration must become 15).
  *Remind Sanjay once the other items on this list are done.*
- [ ] **Will it fit?** page: deployed, but needs many changes. To be discussed.
- [ ] **Billing**: on hold, plans exist (per token vs awake GPU time, currency, rate, cost display, CSV export,
  GPU time per server and per key).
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
- [ ] **Not yet verified on hardware** (on hold): two-GPU test of the 0.10.2 image, sleep with tensor parallel 2,
  Blackwell GPUs.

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
