#!/usr/bin/env python3
"""LMCache + vLLM sleep mode lab test. LAB ONLY: run on the L4 POC, never on a production GPU server.

Question: after vLLM sleeps (level 1) and wakes, does a prompt that was cached before still come
back from the cache?  Two containers are tried, one after the other (same small model, same prompt):

  control    plain vLLM prefix cache              (expected: nothing cached after a wake)
  lmcache    LMCacheConnectorV1, CPU memory tier  (the thing we want to know about)

Build the image first (see Dockerfile), then:   python3 lmcache_lab.py --image vllm-lmcache-lab
Needs: docker, the NVIDIA runtime, about 12 GiB of free GPU memory, internet for the model download.
Only the standard library is used. Nothing is left running; the containers are removed at the end.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import subprocess
import sys
import time
import urllib.error
import urllib.request

PORT = 8099
NAME = "lmcache-lab"


def sh(*args: str, check: bool = True) -> str:
    r = subprocess.run(args, capture_output=True, text=True)
    if check and r.returncode:
        sys.exit(f"command failed: {' '.join(args[:4])} ...\n{r.stderr.strip() or r.stdout.strip()}")
    return (r.stdout + r.stderr).strip()


def free_gpu_mib() -> int:
    out = sh("nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits")
    return int(out.splitlines()[0])


def call(method: str, path: str, body: dict | None = None, timeout: float = 600.0) -> tuple[int, dict]:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(
        f"http://127.0.0.1:{PORT}{path}", data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        return e.code, {"error": e.read().decode()[:300]}


def make_prompt(seed: int, words: int) -> str:
    rnd = random.Random(seed)
    vocab = [f"{rnd.choice('bcdfghklmnprstvz')}{rnd.choice('aeiou')}{rnd.choice('bcdfgklmnprstz')}{rnd.choice('aeiou')}"
             for _ in range(900)]
    return " ".join(rnd.choice(vocab) for _ in range(words))


def ask(model: str, prompt: str) -> dict:
    t0 = time.time()
    code, out = call("POST", "/v1/chat/completions", {
        "model": model, "max_tokens": 8, "temperature": 0,
        "messages": [{"role": "user", "content": "Summarise in one word: " + prompt}],
    })
    dt = time.time() - t0
    if code != 200:
        return {"ok": False, "error": out}
    u = out["usage"]
    details = u.get("prompt_tokens_details") or {}
    return {"ok": True, "prompt": u["prompt_tokens"], "cached": details.get("cached_tokens") or 0,
            "has_field": "cached_tokens" in details, "seconds": round(dt, 2)}


def wait_ready(model_timeout: int = 900) -> None:
    end = time.time() + model_timeout
    while time.time() < end:
        if sh("docker", "inspect", "-f", "{{.State.Running}}", NAME, check=False) != "true":
            sys.exit("container stopped while starting:\n" + sh("docker", "logs", "--tail", "60", NAME))
        try:
            if urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=3).status == 200:
                return
        except Exception:
            pass
        time.sleep(3)
    sys.exit("server did not become ready in time")


def start(image: str, model: str, lmcache: bool, cpu_gb: int, util: float) -> None:
    sh("docker", "rm", "-f", NAME, check=False)
    env = ["-e", "VLLM_SERVER_DEV_MODE=1", "-e", "HF_HOME=/root/.cache/huggingface"]
    extra: list[str] = []
    if lmcache:
        env += ["-e", "LMCACHE_CHUNK_SIZE=256", "-e", "LMCACHE_LOCAL_CPU=True",
                "-e", f"LMCACHE_MAX_LOCAL_CPU_SIZE={cpu_gb}", "-e", "LMCACHE_USE_EXPERIMENTAL=True"]
        extra = ["--kv-transfer-config", '{"kv_connector":"LMCacheConnectorV1","kv_role":"kv_both"}']
    sh("docker", "run", "-d", "--name", NAME, "--gpus", "all", "--ipc=host", "-p", f"127.0.0.1:{PORT}:8000",
       "-v", os.path.expanduser("~/.cache/huggingface") + ":/root/.cache/huggingface", *env, image,
       "--model", model, "--served-model-name", model, "--enable-sleep-mode", "--enable-prompt-tokens-details",
       "--gpu-memory-utilization", str(util), "--max-model-len", "8192", *extra)
    wait_ready()


def scenario(label: str, model: str, prompt: str, other: str) -> list[tuple[str, dict]]:
    rows: list[tuple[str, dict]] = []
    rows.append(("1 first send (cold)", ask(model, prompt)))
    rows.append(("2 same prompt again (warm)", ask(model, prompt)))
    code, out = call("POST", "/sleep?level=1")
    time.sleep(1)
    slept = call("GET", "/is_sleeping")[1]
    print(f"   sleep -> HTTP {code}; is_sleeping={slept}")
    code, out = call("POST", "/wake_up")
    print(f"   wake_up -> HTTP {code}")
    rows.append(("3 same prompt after sleep+wake", ask(model, prompt)))
    rows.append(("4 same prompt again", ask(model, prompt)))
    rows.append(("5 different prompt (control)", ask(model, other)))
    return rows


def show(label: str, rows: list[tuple[str, dict]]) -> None:
    print(f"\n== {label} ==")
    for name, r in rows:
        if not r["ok"]:
            print(f"  {name:34} FAILED {r['error']}")
            continue
        pct = 100 * r["cached"] / r["prompt"] if r["prompt"] else 0
        print(f"  {name:34} prompt {r['prompt']:5}  cached {r['cached']:5} ({pct:3.0f}%)  {r['seconds']:6.2f} s")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", default="vllm-lmcache-lab")
    ap.add_argument("--model", default="Qwen/Qwen2.5-1.5B-Instruct")
    ap.add_argument("--words", type=int, default=2500, help="prompt length in words (about 1.4 tokens each)")
    ap.add_argument("--cpu-gb", type=int, default=4, help="LMCache CPU memory tier size")
    ap.add_argument("--gpu-util", type=float, default=0.30)
    ap.add_argument("--only", choices=["control", "lmcache"], help="run just one of the two")
    a = ap.parse_args()

    need = int(a.gpu_util * 24576) + 2048
    free = free_gpu_mib()
    if free < need:
        sys.exit(f"only {free} MiB of GPU memory is free, need about {need}. Put the other models to sleep first.")

    prompt, other = make_prompt(1, a.words), make_prompt(2, a.words)
    results: dict[str, list[tuple[str, dict]]] = {}
    logs = ""
    try:
        for label in ("control", "lmcache"):
            if a.only and a.only != label:
                continue
            print(f"\n-- starting {label} container ({a.model}) ...")
            start(a.image, a.model, label == "lmcache", a.cpu_gb, a.gpu_util)
            results[label] = scenario(label, a.model, prompt, other)
            if label == "lmcache":
                logs = sh("docker", "logs", NAME, check=False)
            sh("docker", "rm", "-f", NAME, check=False)
    finally:
        sh("docker", "rm", "-f", NAME, check=False)

    for label, rows in results.items():
        show(label, rows)
    if logs:
        keep = [ln for ln in logs.splitlines()
                if any(k in ln for k in ("Stored", "Retrieved", "retrieve", "LMCache", "Reset", "reset", "Error", "error"))]
        print("\n== LMCache log lines (last 40 of interest) ==")
        print("\n".join(keep[-40:]) or "(none)")
    print("\nHow to read it: in the lmcache table, row 3 matters. Cached well above 0 and a lower time than "
          "row 1 means the cache survived the sleep. 0 cached means the sleep wiped it. A failure at row 3 means "
          "the wake itself broke.")


if __name__ == "__main__":
    main()
