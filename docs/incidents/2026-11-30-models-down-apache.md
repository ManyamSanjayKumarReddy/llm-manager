# Incident: both ops-local-2 models DOWN for about 2 days (Apache down)

- **Detected:** Mon 30 Nov 2026, from the Overview page (both models DOWN, "rejected · backend is down" events).
- **Resolved:** Mon 30 Nov 2026, about 10:15 IST, by restarting Apache on ops-local-2.
- **Impact:** every request to `gpt-oss-20b` and `qwen2.5-7b` got a 503 from Wakeful from roughly 28 Nov until the fix.
- **Not affected:** the vLLM containers (up and asleep the whole time), the GPUs, Wakeful itself, and the other server's model (`qwen3-vl-8b`).

## Root cause

Apache on ops-local-2 was down. It is the only hop between Wakeful and the two containers.

Both models are registered in Wakeful with container addresses on one public host:

- `gpt-oss-20b`  -> `https://llm-demo.starsystems.in/gpt`
- `qwen2.5-7b`   -> `https://llm-demo.starsystems.in/qwen`

`llm-demo.starsystems.in` resolves to ops-local-2 itself (`14.195.196.163`). Apache there (`/etc/apache2/sites-enabled/llm-demo.conf`) forwards the two paths to the containers on `127.0.0.1:8025` and `127.0.0.1:8026`. With Apache down, nothing listened on 80 or 443, every connection was refused, and Wakeful marked both models DOWN.

Apache's own log (host time, IST):

```
Nov 28 06:32:05  Stopping apache2
Nov 28 06:32:07  Starting apache2
Nov 28 06:32:07  (98)Address already in use: AH00072: make_sock: could not bind to address 0.0.0.0:80
Nov 28 06:32:07  no listening sockets available, shutting down
Nov 28 06:32:07  Failed to start apache2.service
```

The stock unit has `Restart=on-abort`, which does not restart after a failed start, so it stayed dead until someone ran `systemctl restart apache2`.

### Not established

- What stopped and restarted Apache at 06:32 on 28 Nov (cron, logrotate, a package upgrade or a person).
- What held port 80 at that moment (probably Apache's own old process still shutting down; unconfirmed).

## What Wakeful showed

- Overview: both models DOWN. Events: `gpt-oss-20b rejected · model gpt-oss-20b backend is down`.
- Backend error log (`/var/log/llm-manager/backend-error.log`), every 15 s per model:
  `WARNING llm_manager.engine.manager: model gpt-oss-20b unreachable: All connection attempts failed`
- `All connection attempts failed` is an immediate TCP connect failure (refused or unreachable), not a timeout or an HTTP error. That points at the network hop, not at vLLM.

## How it was diagnosed

1. On ops-local-2: `curl http://127.0.0.1:8025/is_sleeping` and `:8026` -> both `{"is_sleeping":true}` 200. Containers fine, so the problem was between Wakeful and the box.
2. The vLLM container logs showed Wakeful's 15 s probes stopping abruptly on 27 Nov, so the traffic was no longer arriving.
3. No agent on ops-local-2 (the agent is optional), no SSH forward on opslocal. The model's container address (Admin -> Models) gave the real route: the Apache vhost above.
4. `curl https://llm-demo.starsystems.in/...` -> `Connection refused`. `systemctl status apache2` -> failed since 28 Nov 06:32.
5. `apachectl configtest` -> Syntax OK, then `systemctl restart apache2`.
6. From **opslocal**: `curl https://llm-demo.starsystems.in/gpt/is_sleeping` -> `{"is_sleeping":true}` 200. Models left DOWN within about 15 s with no Wakeful restart.

Note: the same curl run on ops-local-2 itself returned 403 after Apache came back. That was misleading; the vhost config was not read, but it is most likely an IP restriction that allows opslocal. Always test from opslocal, the machine Wakeful runs on.

## Fix applied

- `systemctl restart apache2` on ops-local-2.
- Drop-in `/etc/systemd/system/apache2.service.d/override.conf`:

  ```
  [Service]
  Restart=on-failure
  RestartSec=10
  ```

  followed by `systemctl daemon-reload`. A failed start now retries every 10 s.

## Follow-ups

- [ ] Find what restarts Apache (check `/etc/cron.d`, `/etc/logrotate.d/apache2`, `crontab -l`, the journal around 28 Nov 06:32). A `restart` should be a `reload`.
- [ ] Alert when a model has been DOWN for a few minutes (email or Slack). Nobody noticed for 2 days.
- [ ] Show the reason on the DOWN card (for example "connection refused to llm-demo.starsystems.in"); today it is only in the log.

## Quick checklist: a model is DOWN but its container is Up

1. Is the engine alive? On the GPU server: `curl -s -m 5 http://127.0.0.1:<port>/is_sleeping`.
   - No answer: engine dead. `docker logs --tail 50 <container>`, then `docker restart <container>` and wait for "Application startup complete".
   - Answers: the problem is between Wakeful and the server.
2. What does Wakeful say? On opslocal: `grep -i unreachable /var/log/llm-manager/backend-error.log | tail`.
3. What address does Wakeful use? Admin -> Models -> the model -> Container address.
4. From **opslocal**: `curl -sv -m 8 <address>/is_sleeping`.
   - Refused or timed out: whatever serves that address is down (here: Apache). `systemctl status` it on that server.
   - 502 or 503: the proxy is up but cannot reach the container.
   - 403: the proxy rejected opslocal (IP or auth rule).

## Related, separate incident

On 25-26 Nov `gpt-oss-20b`'s engine crashed when Wakeful restarted and put it to sleep under a request still running from the old process (stock vLLM 0.10.1 does not abort requests on `/sleep`). Fixed in `6beeebc`. Different cause from this one.
