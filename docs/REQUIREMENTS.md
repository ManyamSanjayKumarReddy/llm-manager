# What a GPU server needs

<!-- Generated from backend/src/llm_manager/core/requirements.py. Do not edit by hand: run `python -m llm_manager.core.requirements > docs/REQUIREMENTS.md`. -->

Wakeful's "Verify this server" checks these for you (Servers page).

## NVIDIA GPUs that nvidia-smi can read

Wakeful has been tested on Ada (RTX 4090, L4) and Blackwell (RTX 5060 Ti, RTX PRO 4500) GPUs. The number of GPUs you register for the server should match what the machine has.

## NVIDIA driver 570 or newer

The vLLM image Wakeful starts (v0.10.2) is built on CUDA 12.8, which driver 570 supports. It was tested with driver 580, and the earlier v0.10.1 image with 570. An older driver may fail with a CUDA error when a model starts. vLLM 0.17 and newer do not run on driver 570.

## Docker, with the NVIDIA container runtime

Models run in Docker containers, and `docker info` must list the `nvidia` runtime. When Docker or the NVIDIA Container Toolkit are missing, the install command offers to install them (and, on Ubuntu, the driver).

## The vLLM image

Containers are made from one vLLM image (the build whose /sleep aborts running requests). It is downloaded the first time it is needed, which takes a few minutes.

## RAM at least as large as the GPU memory

A sleeping model keeps a copy of its weights in the server's RAM, and it takes more than the weights themselves: with vLLM 0.10.2 plan about twice the size of the model files plus 3 GB for each model. This check is only the minimum; how many models can sleep at once depends on their sizes (see docs/CAPACITY.md).

## At least 50 GB free for the model cache

Models are downloaded once and kept in the cache folder. One model is often 10 to 40 GB.

## A way out to Hugging Face

Models are downloaded from huggingface.co. Without it only models already in the cache can start.

## No inbound ports

The agent connects out to Wakeful over an encrypted WebSocket. Nothing has to be opened on the server's firewall for Wakeful to reach it.
