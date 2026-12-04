# How many models fit on a GPU server

Models that share a GPU are never awake together. A sleeping model gives its GPU memory back and keeps a
copy of its weights in the server's RAM. So two checks decide what fits:

1. **GPU:** each model, alone and awake, must fit in its memory share.
2. **RAM:** all models together must fit in the server's RAM.

All sizes here are in GB of 1024³ bytes. The measurements are from one NVIDIA L4 (22.5 GB, 78.5 GB RAM),
vLLM 0.10.2 (Wakeful's patched image), sleep level 1, December 2026.

## 1. GPU: does one model fit?

```
bytes per KV token = 2 × layers × KV heads × head size × bytes per value (2 for a 16-bit cache)
KV cache           = requests × context length × bytes per KV token
needed             = weights + KV cache + 2 (runtime)
fits when            needed ≤ GPU memory × memory share
```

`layers`, `num_key_value_heads` and `head_dim` come from the model's `config.json` (without `head_dim`,
use `hidden_size / num_attention_heads`). Weights are the `.safetensors` files on Hugging Face (for
gpt-oss, leave out `original/`). vLLM only requires room for one request of full length; with less KV
cache than `requests × context length`, long requests take turns.

Measured for `Qwen/Qwen2.5-14B-Instruct-AWQ` (16k context, 2 requests, share 0.85):

| | Calculated beforehand | vLLM reported |
|---|---|---|
| Weights loaded | 9.29 (files) | 9.38 |
| KV cache | 8.3 (assuming 1.5 runtime) | 7.84 |
| KV tokens | about 45,000 | 42,816 |

`7.84 GB / 196,608 bytes` is exactly 42,816, so the per-token formula holds. The runtime part was 1.9 GB.
`gpt-oss-20b` loads about 0.9 GB more than its files (13.7 against 12.8).

A sleeping model still holds a little GPU memory: about 0.4 GB each on the L4 (1 to 1.4 GB was seen on
other cards).

## 2. RAM: how many can sleep?

### Planning figure

```
RAM per model = 2 × weight files + 3
budget        = total RAM − 3 (operating system) − 8 (spare)
fits when       sum over all models ≤ budget
```

The sleep copy stays in RAM while the model is awake (available RAM did not change when a model woke), so
count every model all the time.

### Measured (all asleep)

| Model | Weight files | Process memory (`anon`) | Shared memory (`shmem`) | Really held | Planning figure |
|---|---|---|---|---|---|
| `Qwen2.5-7B-Instruct-AWQ` | 5.19 | 2.2 | 10.52 | 12.7 | 13.4 |
| `Qwen2.5-14B-Instruct-AWQ` | 9.29 | 2.8 | 15.77 | 18.5 | 21.6 |
| `gpt-oss-20b` | 12.82 | 2.2 | 26.73 | 28.9 | 28.6 |

The planning figure is not a guaranteed upper limit: `gpt-oss-20b` exceeds it by 0.3 GB.

To measure a model, use `anon + shmem`, not the `MEM USAGE` of `docker stats`, which also counts file
cache that Linux can take back:

```bash
docker exec CONTAINER grep -E "^(anon|shmem) " /sys/fs/cgroup/memory.stat
```

### Why it is more than the weights

vLLM 0.10.2 copies each block of weight memory into pinned host memory when it sleeps
(`vllm/device_allocator/cumem.py`), and PyTorch 2.8.0's pinned allocator rounds every block up to the next
power of two (`aten/src/ATen/core/CachingHostAllocator.h`). A 65 MB weight therefore takes 128 MB of RAM.

Applying that rounding to the tensor sizes in the model files (after joining q/k/v and gate/up the way
vLLM does) gives:

| Model | Calculated `shmem` | Measured | Difference |
|---|---|---|---|
| Qwen 14B AWQ | 15.62 | 15.77 | −0.9% |
| Qwen 7B AWQ | 9.89 | 10.52 | −6.0% |
| `gpt-oss-20b` | 15.08 | 26.73 | −43.6% |

The two Qwen models are explained well. `gpt-oss-20b` is not: vLLM converts its weights while loading, and
the extra memory has not been traced yet.

## 3. Traffic

Only one model per GPU runs at a time. On the L4 a wake takes about 0.75 s (7B), 0.9 s (14B) and 1.2 s
(`gpt-oss-20b`), and a request that causes a swap waits about 2 to 2.5 s in all. Models that are busy at
the same time take turns.

## Adding a model

1. Check both formulas above, or use the **Will it fit?** page (see
   [`ESTIMATOR-PLAN.md`](ESTIMATOR-PLAN.md)).
2. Keep the other models on that GPU asleep and uncalled while it loads (Wakeful does not yet count a
   loading model as using the GPU).
3. Once it sleeps, measure its RAM, and check what vLLM reported:
   `docker logs CONTAINER 2>&1 | grep -E "Model loading took|Available KV cache memory|GPU KV cache size"`

Tested on the L4: `gpt-oss-20b` (16k, 4 requests, share 0.85), Qwen 7B AWQ (16k, 8 requests, share 0.8) and
Qwen 14B AWQ (16k, 2 requests, share 0.85), all three registered at once. Other models, other GPUs, other
vLLM versions and tensor parallelism have not been measured this way.
