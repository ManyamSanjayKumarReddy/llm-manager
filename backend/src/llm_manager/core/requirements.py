"""What a GPU server needs to run Wakeful's models: one list, used by the page and the checks.

"Verify this server" (``services/verify.py``) judges a server by the numbers here, and the
dashboard and ``docs/REQUIREMENTS.md`` print the same list, so the three can never disagree.
``docs/REQUIREMENTS.md`` is generated from ``render_markdown``; a test fails when it is stale.
"""

import sys
from dataclasses import dataclass

# The newest CUDA that driver 570 supports is 12.8, which is what the vLLM image Wakeful starts
# (v0.10.2) is built on. vLLM 0.17 and newer need a newer driver.
MIN_DRIVER_MAJOR = 570
DISK_FAIL_FREE_GB = 10.0  # less than this cannot hold even one model
DISK_WARN_FREE_GB = 50.0  # models are tens of gigabytes each
BUSY_GPU_FRACTION = 0.05  # a GPU with more than this in use is "holding something"


@dataclass(frozen=True)
class Requirement:
    """One thing a server needs, in words an administrator can act on."""

    id: str
    title: str
    text: str


REQUIREMENTS: tuple[Requirement, ...] = (
    Requirement(
        "gpu",
        "NVIDIA GPUs that nvidia-smi can read",
        "Wakeful has been tested on Ada (RTX 4090, L4) and Blackwell (RTX 5060 Ti, RTX PRO 4500) "
        "GPUs. The number of GPUs you register for the server should match what the machine has.",
    ),
    Requirement(
        "driver",
        f"NVIDIA driver {MIN_DRIVER_MAJOR} or newer",
        "The vLLM image Wakeful starts (v0.10.2) is built on CUDA 12.8, which driver "
        f"{MIN_DRIVER_MAJOR} supports. It was tested with driver 580, and the earlier v0.10.1 "
        f"image with {MIN_DRIVER_MAJOR}. An older driver may fail with a CUDA error when a model "
        f"starts. vLLM 0.17 and newer do not run on driver {MIN_DRIVER_MAJOR}.",
    ),
    Requirement(
        "docker",
        "Docker, with the NVIDIA container runtime",
        "Models run in Docker containers, and `docker info` must list the `nvidia` runtime. "
        "When Docker or the NVIDIA Container Toolkit are missing, the install command offers to "
        "install them (and, on Ubuntu, the driver).",
    ),
    Requirement(
        "image",
        "The vLLM image",
        "Containers are made from one vLLM image (the build whose /sleep aborts running "
        "requests). It is downloaded the first time it is needed, which takes a few minutes.",
    ),
    Requirement(
        "ram",
        "RAM at least as large as the GPU memory",
        "A sleeping model keeps a copy of its weights in the server's RAM, and it takes more than "
        "the weights themselves: with vLLM 0.10.2 plan about twice the size of the model files "
        "plus 3 GB for each model. This check is only the minimum; how many models can sleep at "
        "once depends on their sizes (see docs/CAPACITY.md).",
    ),
    Requirement(
        "disk",
        f"At least {DISK_WARN_FREE_GB:g} GB free for the model cache",
        "Models are downloaded once and kept in the cache folder. One model is often 10 to 40 GB.",
    ),
    Requirement(
        "hub",
        "A way out to Hugging Face",
        "Models are downloaded from huggingface.co. Without it only models already in the "
        "cache can start.",
    ),
    Requirement(
        "network",
        "No inbound ports",
        "The agent connects out to Wakeful over an encrypted WebSocket. Nothing has to be "
        "opened on the server's firewall for Wakeful to reach it.",
    ),
)


def render_markdown() -> str:
    """The list as ``docs/REQUIREMENTS.md``."""
    lines = [
        "# What a GPU server needs",
        "",
        "<!-- Generated from backend/src/llm_manager/core/requirements.py. Do not edit by hand: "
        "run `python -m llm_manager.core.requirements > docs/REQUIREMENTS.md`. -->",
        "",
        'Wakeful\'s "Verify this server" checks these for you (Servers page).',
        "",
    ]
    for requirement in REQUIREMENTS:
        lines += [f"## {requirement.title}", "", requirement.text, ""]
    return "\n".join(lines).rstrip() + "\n"


if __name__ == "__main__":  # pragma: no cover
    sys.stdout.write(render_markdown())
