"""Looks at a server before a container is created on it: ports, names and GPU memory.

The agent shares the server's network, so it can say which ports already listen and which
containers (anyone's, not only ours) are there. The rules are plain functions of that data.
"""

from typing import Any

from llm_manager.schemas.containers import PreflightFinding, PreflightOut

FIRST_PORT = 8025
_BUSY_GPU_FRACTION = 0.05  # a GPU with more than this in use is "holding something"
_MIN_USEFUL_SHARE_PCT = 10
_MAX_PORT = 65535


def free_port(taken: set[int], start: int = FIRST_PORT) -> int:
    """The first port from ``start`` that nothing uses."""
    port = start
    while port in taken and port < _MAX_PORT:
        port += 1
    return port


def _port_findings(
    port: int,
    listening: set[int],
    by_port: dict[int, dict[str, Any]],
    model_ports: dict[int, str],
) -> list[PreflightFinding]:
    if port in by_port:
        holder = by_port[port]
        who = f"the container {holder['name']}"
        if not holder.get("managed"):
            who += " (not created by Wakeful)"
        message = f"Port {port} is already used by {who}."
    elif port in listening:
        message = f"Port {port} is already in use by another program on this server."
    elif port in model_ports:
        message = (
            f"Port {port} belongs to the model '{model_ports[port]}' (its container is stopped)."
        )
    else:
        return []
    return [PreflightFinding(level="error", code="port", message=message)]


def _gpu_findings(
    gpus: list[int],
    memory_share: float,
    host: dict[str, Any],
    containers: list[dict[str, Any]],
) -> list[PreflightFinding]:
    findings: list[PreflightFinding] = []
    known = {g["index"]: g for g in host.get("gpus", [])}
    for index in gpus:
        gpu = known.get(index)
        if gpu is None:
            if known:
                message = f"This server has no GPU {index}."
                findings.append(PreflightFinding(level="error", code="gpu", message=message))
            continue
        total, used = gpu["memory_total_mb"], gpu["memory_used_mb"]
        free = total - used
        if total > 0 and memory_share * total > free:
            fits = int(free / total * 100) - 2
            advice = (
                f" Use {fits}% or less."
                if fits >= _MIN_USEFUL_SHARE_PCT
                else (" Free the GPU first.")
            )
            findings.append(
                PreflightFinding(
                    level="warning",
                    code="memory",
                    message=(
                        f"GPU {index} has {free / 1024:.1f} GiB free of {total / 1024:.1f}, but "
                        f"{memory_share:.0%} needs {memory_share * total / 1024:.1f} GiB. "
                        f"vLLM will refuse to start.{advice}"
                    ),
                )
            )
        if total > 0 and used / total > _BUSY_GPU_FRACTION:
            others = [c["name"] for c in containers if c.get("running") and not c.get("managed")]
            if others:
                findings.append(
                    PreflightFinding(
                        level="warning",
                        code="holder",
                        message=(
                            f"GPU {index} already has {used / 1024:.1f} GiB in use. These "
                            "containers on the server are not managed by Wakeful and may hold "
                            f"it: {', '.join(others)}."
                        ),
                    )
                )
    return findings


def evaluate(
    *,
    port: int,
    name: str | None,
    gpus: list[int],
    memory_share: float,
    preflight: dict[str, Any],
    host: dict[str, Any] | None,
    model_ports: dict[int, str],
) -> PreflightOut:
    """The findings for one planned container (``model_ports``: port to the model owning it)."""
    containers: list[dict[str, Any]] = preflight.get("containers", [])
    listening = set(preflight.get("listening_ports", []))
    by_port = {p: c for c in containers if c.get("running") for p in c.get("ports", [])}
    taken = listening | set(by_port) | set(model_ports)
    findings = _port_findings(port, listening, by_port, model_ports)
    if name and any(c.get("name") == name for c in containers):
        message = f"A container called {name} already exists on this server."
        findings.append(PreflightFinding(level="error", code="name", message=message))
    if host is not None:
        findings += _gpu_findings(gpus, memory_share, host, containers)
    return PreflightOut(
        checked=True,
        ok=not any(f.level == "error" for f in findings),
        suggested_port=free_port(taken),
        findings=findings,
    )
