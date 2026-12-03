# vLLM 0.10.2 that aborts running requests inside /sleep (what vLLM >= 0.17 does), for servers whose
# NVIDIA driver is too old for the CUDA 12.9 images. Build on the GPU server:
#   docker build -t vllm-openai:v0.10.2-abortsleep scripts/vllm-abort-sleep
# then run it exactly like vllm/vllm-openai:v0.10.2 (same flags, only the image name changes).
# 0.10.2 is the first release with the gpt-oss tool-call parser (--tool-call-parser openai).
# For 0.10.1 add: --build-arg BASE=vllm/vllm-openai:v0.10.1
ARG BASE=vllm/vllm-openai:v0.10.2
FROM ${BASE}
COPY patch.py /tmp/patch.py
RUN python3 /tmp/patch.py && rm /tmp/patch.py
