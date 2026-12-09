"""Control the vLLM containers on a server through its agent (admins only)."""

from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from llm_manager.api.deps import AdminDep, ContainerDep, client_ip
from llm_manager.api.pagination import PageDep
from llm_manager.schemas.containers import (
    CommandPreview,
    ContainerCreate,
    ContainerOut,
    ContainerRecreate,
    ContainerSettings,
    HostOut,
    LogsOut,
    PreflightOut,
)
from llm_manager.schemas.pagination import Page

router = APIRouter(prefix="/api/servers/{server}", tags=["containers"])


@router.get("/host")
async def server_host(server: str, _: AdminDep, container: ContainerDep) -> HostOut:
    """GPU, memory and disk figures of the server (not stored)."""
    return await container.containers.host(server)


@router.get("/containers")
async def list_containers(
    server: str, _: AdminDep, container: ContainerDep, paging: PageDep
) -> Page[ContainerOut]:
    """One page of the containers the server's agent manages."""
    every = await container.containers.list(server)
    items = every[paging.offset : paging.offset + paging.page_size]
    return Page.of(items, len(every), paging.page, paging.page_size)


@router.get("/preflight")
async def server_preflight(
    server: str,
    _: AdminDep,
    container: ContainerDep,
    port: Annotated[int, Query(ge=1024, le=65535)],
    gpus: Annotated[str, Query(pattern=r"^\d{1,2}(,\d{1,2}){0,15}$")] = "0",
    memory_share: Annotated[float, Query(ge=0.1, le=0.98)] = 0.9,
    name: Annotated[str | None, Query(max_length=63)] = None,
) -> PreflightOut:
    """Before creating a container: is the port free, the name unused, is there GPU memory?"""
    return await container.containers.preflight(
        server,
        port=port,
        name=name,
        gpus=[int(g) for g in gpus.split(",")],
        memory_share=memory_share,
    )


@router.post("/containers/preview")
async def preview_container(
    server: str, body: ContainerCreate, _: AdminDep, container: ContainerDep
) -> CommandPreview:
    """The docker run command these settings would create (secrets shown as ********)."""
    return await container.containers.preview(server, body)


@router.post("/containers", status_code=status.HTTP_201_CREATED)
async def create_container(
    server: str, body: ContainerCreate, request: Request, admin: AdminDep, container: ContainerDep
) -> ContainerOut:
    """Create a vLLM container (and, if asked, register it as a model)."""
    return await container.containers.create(
        server, body, actor=admin.username, ip=client_ip(request, container)
    )


@router.get("/containers/{name}/settings")
async def container_settings(
    server: str, name: str, _: AdminDep, container: ContainerDep
) -> ContainerSettings:
    """What the container was created with (never its API key or token)."""
    return await container.containers.settings(server, name)


@router.post("/containers/{name}/recreate/preview")
async def preview_recreate(
    server: str, name: str, body: ContainerRecreate, _: AdminDep, container: ContainerDep
) -> CommandPreview:
    """The command the recreated container would be made with. Nothing is touched."""
    return await container.containers.preview_recreate(server, name, body)


@router.post("/containers/{name}/recreate")
async def recreate_container(
    server: str,
    name: str,
    body: ContainerRecreate,
    request: Request,
    admin: AdminDep,
    container: ContainerDep,
) -> ContainerOut:
    """Replace the container by one with changed settings (refused while its model is busy)."""
    return await container.containers.recreate(
        server, name, body, actor=admin.username, ip=client_ip(request, container)
    )


@router.get("/containers/{name}/logs")
async def container_logs(
    server: str,
    name: str,
    _: AdminDep,
    container: ContainerDep,
    tail: Annotated[int, Query(ge=1, le=2000)] = 200,
) -> LogsOut:
    """The last lines the container printed."""
    return await container.containers.logs(server, name, tail)


@router.post("/containers/{name}/start")
async def start_container(
    server: str, name: str, request: Request, admin: AdminDep, container: ContainerDep
) -> ContainerOut:
    """Start a stopped container."""
    return await container.containers.start(
        server, name, actor=admin.username, ip=client_ip(request, container)
    )


@router.post("/containers/{name}/stop")
async def stop_container(
    server: str, name: str, request: Request, admin: AdminDep, container: ContainerDep
) -> ContainerOut:
    """Stop a container. Refused while the model it runs is busy."""
    return await container.containers.stop(
        server, name, actor=admin.username, ip=client_ip(request, container)
    )


@router.post("/containers/{name}/restart")
async def restart_container(
    server: str, name: str, request: Request, admin: AdminDep, container: ContainerDep
) -> ContainerOut:
    """Restart a container. Refused while the model it runs is busy."""
    return await container.containers.restart(
        server, name, actor=admin.username, ip=client_ip(request, container)
    )


@router.delete("/containers/{name}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_container(
    server: str,
    name: str,
    request: Request,
    admin: AdminDep,
    container: ContainerDep,
    remove_model: Annotated[
        bool, Query(description="also remove the model registered for it")
    ] = False,
) -> None:
    """Delete a container. A model registered for it is only removed with ``remove_model``."""
    await container.containers.remove(
        server,
        name,
        remove_model=remove_model,
        actor=admin.username,
        ip=client_ip(request, container),
    )
