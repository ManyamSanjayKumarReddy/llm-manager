"""The container Wakeful may ask for, and how it becomes a ``docker run`` argument list.

Nothing here is ever given to a shell. The list is passed to ``docker`` directly, every field is
checked first, and secrets travel in the environment of the docker process (``-e NAME`` with no
value), so they never appear in a process listing.

The arguments mirror the command the dashboard shows (``web/src/lib/vllmCommand.ts``); the shared
fixture ``tests/golden_commands.json`` keeps the two in step.
"""

import os
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from wakeful_agent.errors import SpecError
from wakeful_agent.settings import Settings

MANAGED_LABEL = "wakeful.managed"
LABEL_PORT = "wakeful.port"
LABEL_GPUS = "wakeful.gpus"
LABEL_MODEL = "wakeful.model"
LABEL_COMMAND = (
    "wakeful.command"  # the command that made the container, secrets hidden, newlines as \\n
)
CACHE_MOUNT = "/root/.cache/huggingface"

_NAME = r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}$"
_MODEL = r"^[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)?$"
_PARSER = r"^[a-z0-9_]{1,40}$"
_EXTRA = re.compile(r"^[A-Za-z0-9_.:/=, @+-]{0,300}$")
_IMAGE = re.compile(r"^([a-z0-9][a-z0-9._/-]*):([A-Za-z0-9][A-Za-z0-9._-]{0,127})$")
_SECRET = re.compile(r"^[\x21-\x7e]{1,512}$")

# vLLM flags the agent sets itself: letting the caller repeat them would change what Wakeful needs.
_RESERVED_FLAGS = frozenset(
    {
        "--model",
        "--host",
        "--port",
        "--api-key",
        "--enable-sleep-mode",
        # Not --enable-prompt-tokens-details: an on/off flag that is harmless twice, and models
        # may already carry it in their extra arguments from before Wakeful set it.
        "--tensor-parallel-size",
        "-tp",
        "--max-model-len",
        "--max-num-seqs",
        "--gpu-memory-utilization",
        "--tokenizer-mode",
        "--enable-auto-tool-choice",
        "--tool-call-parser",
        "--download-dir",
        "--ssl-keyfile",
        "--ssl-certfile",
        "--trust-remote-code",
    }
)


class ContainerSpec(BaseModel):
    """A vLLM container with sleep mode switched on."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(pattern=_NAME)]
    model: Annotated[str, Field(pattern=_MODEL, max_length=200)]
    image: Annotated[str, Field(max_length=200, description="repository:tag, from the allowlist")]
    port: Annotated[int, Field(ge=1024, le=65535, description="on 127.0.0.1 of this server")]
    gpus: Annotated[list[int], Field(min_length=1, max_length=16)]
    cache_dir: Annotated[str, Field(max_length=300)]
    api_key: SecretStr | None = None
    hf_token: SecretStr | None = None
    max_model_len: Annotated[int, Field(ge=256)] = 8192
    max_num_seqs: Annotated[int, Field(ge=1)] = 16
    memory_share: Annotated[float, Field(ge=0.1, le=0.98)] = 0.9
    allow_long_context: bool = False
    tool_calling: bool = False
    tool_parser: Annotated[str, Field(pattern=_PARSER)] = "openai"
    auto_restart: bool = True
    extra_args: Annotated[str, Field(max_length=300)] = ""
    memory_gb: Annotated[int | None, Field(ge=1, le=2048)] = None
    cpus: Annotated[float | None, Field(gt=0, le=512)] = None


class ContainerChanges(BaseModel):
    """What may change when a container is recreated; only the fields sent are changed.

    A field sent as null is cleared (no API key, no memory limit). The name, model, port and GPUs
    stay as they are: they tie the container to its model in Wakeful.
    """

    model_config = ConfigDict(extra="forbid")

    image: Annotated[str, Field(max_length=200)] | None = None
    cache_dir: Annotated[str, Field(max_length=300)] | None = None
    api_key: SecretStr | None = None
    hf_token: SecretStr | None = None
    max_model_len: Annotated[int, Field(ge=256)] | None = None
    max_num_seqs: Annotated[int, Field(ge=1)] | None = None
    memory_share: Annotated[float, Field(ge=0.1, le=0.98)] | None = None
    allow_long_context: bool | None = None
    tool_calling: bool | None = None
    tool_parser: Annotated[str, Field(pattern=_PARSER)] | None = None
    auto_restart: bool | None = None
    extra_args: Annotated[str, Field(max_length=300)] | None = None
    memory_gb: Annotated[int, Field(ge=1, le=2048)] | None = None
    cpus: Annotated[float, Field(gt=0, le=512)] | None = None


@dataclass(frozen=True)
class RunCommand:
    """Arguments for ``docker`` plus the secrets docker must read from its environment."""

    argv: list[str]
    env: dict[str, str] = field(default_factory=dict)
    port: int = 0
    text: str = ""  # the same command for people to read: line breaks, secrets shown as ********


_HIDDEN = "********"
_QUOTED_BY_DOCKER = re.compile(
    r'^"device=[0-9,]+"$'
)  # docker wants these quotes in the value itself


def _word(token: str) -> str:
    return token if _QUOTED_BY_DOCKER.match(token) else shlex.quote(token)


def render_command(argv: list[str], secret_names: set[str]) -> str:
    """The ``docker run`` command as people would type it: one option per line, secrets hidden.

    Only for display and for the label that remembers it; the real call never goes through a shell.
    """
    words: list[str] = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "-e" and i + 1 < len(argv) and argv[i + 1] in secret_names:
            words.append(f"-e {argv[i + 1]}={_HIDDEN}")
            i += 2
            continue
        takes_value = arg.startswith("-") and "=" not in arg and arg != "-d"
        if takes_value and i + 1 < len(argv) and not argv[i + 1].startswith("-"):
            words.append(f"{arg} {_word(argv[i + 1])}")
            i += 2
            continue
        words.append(_word(arg))
        i += 1
    first, rest = words[:2], words[2:]  # "docker run -d" stays on the first line
    lines = [" ".join(["docker", *first]), *rest]
    return " \\\n  ".join(lines)


def encode_label(text: str) -> str:
    """Label values are one line: line breaks become the two characters backslash-n."""
    return text.replace("\n", "\\n")


def decode_label(value: str) -> str:
    """The command back from a label value: the two characters backslash-n are line breaks."""
    return value.replace("\\n", "\n")


def _check_secret(label: str, value: SecretStr | None) -> str | None:
    if value is None or value.get_secret_value() == "":
        return None
    text = value.get_secret_value()
    if not _SECRET.fullmatch(text):
        raise SpecError(f"{label}: one line, no spaces, up to 512 characters")
    return text


def check_image(image: str, settings: Settings) -> None:
    """Refuse an image that is not ``repository:tag`` of an allowed repository."""
    match = _IMAGE.fullmatch(image)
    if match is None:
        raise SpecError("image: use repository:tag, for example vllm/vllm-openai:v0.10.1")
    if match.group(1) not in settings.images:
        allowed = ", ".join(settings.images)
        raise SpecError(f"image: only these repositories are allowed here: {allowed}")


def _check_cache_dir(raw: str, settings: Settings) -> Path:
    if not raw.startswith(("/", "~")) or any(c in raw for c in " \t\n\r:,\0"):
        raise SpecError("cache folder: an absolute path without spaces, colons or commas")
    path = Path(os.path.expanduser(raw))
    resolved = Path(os.path.realpath(path))
    for root in settings.cache_roots:
        root_resolved = Path(os.path.realpath(root))
        if resolved == root_resolved or root_resolved in resolved.parents:
            return resolved
    roots = ", ".join(str(r) for r in settings.cache_roots)
    raise SpecError(f"cache folder: must be inside {roots}")


def _check_extra(extra: str) -> list[str]:
    if not _EXTRA.fullmatch(extra):
        raise SpecError(
            "extra arguments: letters, digits and . : / = , @ + - only "
            "(no quotes or shell characters)"
        )
    tokens = extra.split()
    for token in tokens:
        flag = token.split("=", 1)[0]
        if flag in _RESERVED_FLAGS:
            raise SpecError(f"extra arguments: {flag} is set by Wakeful and cannot be repeated")
    return tokens


def build_run(spec: ContainerSpec, settings: Settings) -> RunCommand:
    """Validate ``spec`` against this server's rules and build the ``docker run`` arguments."""
    check_image(spec.image, settings)
    cache = _check_cache_dir(spec.cache_dir, settings)
    extra = _check_extra(spec.extra_args)
    gpus = sorted(set(spec.gpus))
    if len(gpus) != len(spec.gpus) or gpus[0] < 0 or gpus[-1] >= settings.max_gpus:
        raise SpecError(f"gpus: distinct numbers from 0 to {settings.max_gpus - 1}")
    api_key = _check_secret("API key", spec.api_key)
    hf_token = _check_secret("Hugging Face token", spec.hf_token)

    env: dict[str, str] = {}
    argv = [
        "run",
        "-d",
        "--gpus",
        f'"device={",".join(str(g) for g in gpus)}"',  # docker wants the quotes in the value
        "--name",
        spec.name,
        "--label",
        f"{MANAGED_LABEL}=true",
        "--label",
        f"{LABEL_PORT}={spec.port}",
        "--label",
        f"{LABEL_GPUS}={','.join(str(g) for g in gpus)}",
        "--label",
        f"{LABEL_MODEL}={spec.model}",
    ]
    if spec.auto_restart:
        argv += ["--restart", "unless-stopped"]
    if spec.memory_gb is not None:
        argv += ["--memory", f"{spec.memory_gb}g", "--memory-swap", f"{spec.memory_gb}g"]
    if spec.cpus is not None:
        argv += ["--cpus", f"{spec.cpus:g}"]
    argv += ["-v", f"{cache}:{CACHE_MOUNT}"]
    if api_key:
        env["VLLM_API_KEY"] = api_key
        argv += ["-e", "VLLM_API_KEY"]
    if spec.allow_long_context:
        argv += ["-e", "VLLM_ALLOW_LONG_MAX_MODEL_LEN=1"]
    argv += ["-e", "VLLM_SERVER_DEV_MODE=1"]
    if hf_token:
        env["HUGGING_FACE_HUB_TOKEN"] = hf_token
        argv += ["-e", "HUGGING_FACE_HUB_TOKEN"]
    argv += ["-p", f"127.0.0.1:{spec.port}:8000", "--ipc=host", spec.image]
    argv += ["--model", spec.model]
    if len(gpus) > 1:
        argv += ["--tensor-parallel-size", str(len(gpus))]
    argv += [
        "--enable-sleep-mode",
        "--enable-prompt-tokens-details",  # each answer says how much of its prompt was cached
        "--max-model-len",
        str(spec.max_model_len),
        "--max-num-seqs",
        str(spec.max_num_seqs),
        "--gpu-memory-utilization",
        f"{spec.memory_share:g}",
        "--tokenizer-mode",
        "auto",
    ]
    if spec.tool_calling:
        argv += ["--enable-auto-tool-choice", "--tool-call-parser", spec.tool_parser]
    argv += extra
    argv += ["--host", "0.0.0.0", "--port", "8000"]  # noqa: S104 - inside the container
    text = render_command(argv, set(env))
    at = argv.index(f"{LABEL_MODEL}={spec.model}") + 1  # the command is remembered on the container
    argv[at:at] = ["--label", f"{LABEL_COMMAND}={encode_label(text)}"]
    return RunCommand(argv=argv, env=env, port=spec.port, text=text)


# ---------------------------------------------------------------- reading a container back
_VALUE_FLAGS = {
    "--model",
    "--tensor-parallel-size",
    "--max-model-len",
    "--max-num-seqs",
    "--gpu-memory-utilization",
    "--tokenizer-mode",
    "--tool-call-parser",
    "--host",
    "--port",
}
# Flags ``build_run`` writes itself: read back into fields, not into the extra arguments.
_BOOL_FLAGS = {"--enable-sleep-mode", "--enable-prompt-tokens-details", "--enable-auto-tool-choice"}
_GIB = 2**30


def _flags(cmd: list[str]) -> tuple[dict[str, str], set[str], list[str]]:
    """The vLLM arguments split into known values, known switches and everything else."""
    values: dict[str, str] = {}
    switches: set[str] = set()
    extra: list[str] = []
    i = 0
    while i < len(cmd):
        token = cmd[i]
        if token in _VALUE_FLAGS and i + 1 < len(cmd):
            values[token] = cmd[i + 1]
            i += 2
            continue
        if token in _BOOL_FLAGS:
            switches.add(token)
        else:
            extra.append(token)
        i += 1
    return values, switches, extra


def spec_from_inspect(item: dict[str, Any]) -> ContainerSpec:
    """The settings a managed container was created with, read from ``docker inspect``.

    The secrets come from its environment, where docker keeps them. They stay in the agent: the
    dashboard is only told whether a key or token is set.
    """
    config = item.get("Config") or {}
    host = item.get("HostConfig") or {}
    labels = config.get("Labels") or {}
    env = dict(e.split("=", 1) for e in config.get("Env") or [] if "=" in e)
    values, switches, extra = _flags([str(a) for a in config.get("Cmd") or []])
    cache = next(
        (m.get("Source") for m in item.get("Mounts") or [] if m.get("Destination") == CACHE_MOUNT),
        None,
    )
    port, model, gpus = labels.get(LABEL_PORT), labels.get(LABEL_MODEL), labels.get(LABEL_GPUS)
    if not (port and model and gpus and cache):
        raise SpecError("this container was not made with settings Wakeful can read back")
    memory, nano_cpus = int(host.get("Memory") or 0), int(host.get("NanoCpus") or 0)
    try:
        return ContainerSpec(
            name=str(item.get("Name", "")).lstrip("/"),
            model=model,
            image=str(config.get("Image", "")),
            port=int(port),
            gpus=[int(g) for g in gpus.split(",")],
            cache_dir=str(cache),
            api_key=SecretStr(env["VLLM_API_KEY"]) if env.get("VLLM_API_KEY") else None,
            hf_token=(
                SecretStr(env["HUGGING_FACE_HUB_TOKEN"])
                if env.get("HUGGING_FACE_HUB_TOKEN")
                else None
            ),
            max_model_len=int(values.get("--max-model-len", 8192)),
            max_num_seqs=int(values.get("--max-num-seqs", 16)),
            memory_share=float(values.get("--gpu-memory-utilization", 0.9)),
            allow_long_context=env.get("VLLM_ALLOW_LONG_MAX_MODEL_LEN") == "1",
            tool_calling="--enable-auto-tool-choice" in switches,
            tool_parser=values.get("--tool-call-parser", "openai"),
            auto_restart=(host.get("RestartPolicy") or {}).get("Name") == "unless-stopped",
            extra_args=" ".join(extra),
            memory_gb=round(memory / _GIB) if memory > 0 else None,
            cpus=round(nano_cpus / 1e9, 3) if nano_cpus > 0 else None,
        )
    except (ValueError, KeyError) as error:
        raise SpecError(f"could not read this container's settings back: {error}") from error


def with_changes(spec: ContainerSpec, changes: ContainerChanges | dict[str, Any]) -> ContainerSpec:
    """``spec`` with the fields in ``changes`` replaced (a field sent as null is cleared)."""
    sent = (
        changes
        if isinstance(changes, dict)
        else {k: getattr(changes, k) for k in changes.model_fields_set}
    )
    try:
        return ContainerSpec.model_validate({**dict(spec), **sent})
    except ValidationError as error:  # a field that cannot be cleared was sent as null
        first = error.errors()[0]
        field_name = ".".join(str(part) for part in first["loc"])
        raise SpecError(f"{field_name}: {first['msg']}") from error
