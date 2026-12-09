# Lab image: vLLM 0.10.2 plus an old LMCache release, for the sleep/wake test in lmcache_lab.py.
# LAB ONLY: run it on the L4 POC, never on a production GPU server. Build there:
#   docker build -t vllm-lmcache-lab --build-arg LMCACHE=0.3.15 scripts/lmcache-lab
# Installing LMCache must not change vLLM's torch, so the torch family is pinned with a constraints
# file and the versions are printed before and after (they must be the same).
ARG BASE=vllm/vllm-openai:v0.10.2
FROM ${BASE}
ARG LMCACHE=0.3.15
RUN python3 -c "import torch;print('torch before:',torch.__version__, torch.version.cuda)" \
 && pip freeze | grep -iE '^(torch|torchvision|torchaudio|xformers|vllm|flash[-_]attn|triton)==' > /tmp/pins.txt \
 && cat /tmp/pins.txt \
 && pip install "lmcache==${LMCACHE}" -c /tmp/pins.txt \
 && python3 -c "import torch,lmcache;print('torch after:',torch.__version__, torch.version.cuda);import lmcache.integration.vllm.vllm_v1_adapter as a;print('adapter ok')"
