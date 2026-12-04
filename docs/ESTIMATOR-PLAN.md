# Plan: "Will this model fit?" in Wakeful

Status on 2026-12-04: **the calculation, its API and the “Will it fit?” page are built and tested in the code. Not
deployed, and no prediction has yet been tried on a model that was not used to build it** (see *Blind test*).
Formulas and measurements: [`CAPACITY.md`](CAPACITY.md).

## What it does

On its own page, **Will it fit?** (under Fleet, administrators only), before anything is started:

- Reads the model's `config.json` and `.safetensors` headers from Hugging Face (not the weights).
- Reads the server's GPU, the memory in use on it and the free RAM from its agent.
- Answers **fits / tight / cannot tell / does not fit** for the GPU and for RAM, with the working.
- When the GPU part does not fit, offers a memory share (and, if needed, a shorter context) that does.

The answer is lowered, never raised, when: a model on the server is not running (its sleep copy is not in RAM), the
vLLM version is not 0.10.2, a start-up argument changes memory use, gpt-oss lacks `--cuda-graph-sizes` on a card of
24 GB or less, or the memory share is above what was tried (85% for gpt-oss, 92% otherwise).

## The promise about accuracy

No calculation can be error-free for a model that has never run: part of vLLM's GPU memory depends on the model's
code and is only known once it loads. What can be promised is different and more useful:

1. **It does not say "fits" without a safety margin.** Doubt gives "close" or "unknown", never "fits".
2. **Every figure says where it comes from:**

| Label | Meaning |
|---|---|
| Measured | This model ran with these settings on this kind of GPU and vLLM version |
| Calibrated | Same model family measured before on this vLLM version |
| Estimated | Calculated only; wider margin |
| Not supported | The tool cannot calculate this model; it says so instead of guessing |

3. **It should check itself** (not built yet). After a model starts, Wakeful would read what really happened, show
   predicted against actual, and use the actual figure from then on.

Targets to test against (not yet achieved): GPU within 3% and RAM within 5% for calibrated families; no case where
it said "fits" and the model failed.

## Where each number comes from

| Number | Source | How exact today |
|---|---|---|
| Tensor names, shapes, types | `.safetensors` headers on Hugging Face (read without downloading the weights) | exact |
| Layers, KV heads, head size | `config.json` | exact |
| KV bytes per token | formula | matched vLLM exactly on the 14B (42,816 tokens) |
| Weights loaded on GPU | tensor sizes | +1.0% on the 14B, +6.9% on gpt-oss |
| vLLM runtime memory | measurement | one figure only: 1.9 GB (14B) |
| GPU and RAM of the server | the server's agent, live | exact at that moment |
| Sleeping RAM | tensor sizes with pinned-memory rounding | 14B −0.9%, 7B −6.0%, gpt-oss −43.6% |
| Process memory | measurement | 2.2 to 2.8 GB on three models |

## Limitations to sort out

| # | Limitation | Effect today | What solves it |
|---|---|---|---|
| 1 | gpt-oss sleeping RAM is not explained | only the measured 20B has a trusted figure; others are "Estimated" | trace the extra 11.6 GB on the test server |
| 2 | vLLM runtime memory measured on two models | GPU answers keep a margin | startup log lines of the 7B, then more models and settings |
| 3 | One GPU type, one vLLM version | other setups are "Estimated" and never better than "tight" for another vLLM | measure on them |
| 4 | Models split over several GPUs | "cannot tell" | measure tensor parallelism on a two-GPU server |
| 5 | Only Qwen2 and gpt-oss | Qwen3, Mistral, Llama, vision models: "cannot tell" | add families one at a time after the benchmarks |
| 6 | Servers without an agent (`ops-local-1`, `ops-local-2`) | cannot be checked | install the agent |
| 7 | RAM needed while loading and first going to sleep is not measured | a very tight server could fail during start | watch RAM during the next model start |
| 8 | A loading model is not counted as using its GPU | a model that fits can still fail to load if another is woken meanwhile | fix that gap (separate change) |
| 9 | Speed is not predicted | answers "does it fit", not "how fast" | later, from benchmark results |

Gated models: a Hugging Face token typed on the page is sent to Wakeful with the check, used for that one read and
not stored.

## What the tests show, and what they do not

The measured runs are reproduced: KV cache tokens within one cache block on the 14B and gpt-oss; sleeping RAM within
5% for both Qwen models even when their own measurement is left out. That last figure is **not independent
evidence**: the Qwen correction factor was chosen from those same two models.

## Blind test (to run after the benchmarks)

Predicted on 2026-12-04, before the model has ever been started here. `Qwen/Qwen2.5-3B-Instruct-AWQ` on
`ibm-l4-poc`, 16k context, 4 requests, memory share 0.5, the three other models asleep:

| Figure | Predicted | Allowed at most | Real |
|---|---|---|---|
| Weights on GPU | 2.53 GiB | within 3% | |
| GPU KV cache size | 198,704 tokens | at least 184,144 | |
| Shared memory asleep | 4.07 GiB | | |
| Whole sleep copy | 6.47 GiB | no more than 7.27 GiB | |

## Phases

| Phase | State |
|---|---|
| 0: calibration data | partly: the 7B startup lines and the gpt-oss memory blocks are missing |
| 1: calculation library (`core/fit.py`, `services/model_files.py`) | built, tested |
| 2: API (`POST /api/servers/{server}/fit`) and the “Will it fit?” page | built, tested |
| 2b: checking several models together on that page | not built |
| 3: the agent reports startup figures and container memory; predicted against actual | not built (agent update on each server) |

## Related idea: use less sleeping RAM

Most of the gap between weights and sleeping RAM is PyTorch rounding each pinned block up to a power of two. A patch
to the vLLM image (Wakeful already ships one) that copies weights into memory of the exact size could save about
6 GB for the 14B and 5 GB for the 7B by calculation. Risks: unpinned memory may make waking slower, and it must be
proven on a GPU. **Agreed to try on the test server after the benchmarks.** If it works, the RAM calculation needs a
second set of figures for the patched image.

## Decided on 2026-12-04

1. The four labels and "no false fits", instead of a promise of zero error.
2. More model families after the benchmarks, tested on the L4.
3. Cached prompt tokens are not recorded.
4. The lower-RAM patch is tried after the benchmarks.
