"""``/api/read``: what an access token may see. Every route here only reads.

This is a short list on purpose, so a token never grows more reach than someone wrote down: no
people, API keys, audit trail or container logs, and nothing that changes anything.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from llm_manager.api.deps import ContainerDep, access_principal
from llm_manager.api.pagination import PageDep
from llm_manager.api.routers.models import model_page
from llm_manager.api.routers.status import status_snapshot
from llm_manager.core.requirements import REQUIREMENTS
from llm_manager.schemas.containers import HostOut
from llm_manager.schemas.models import ModelOut
from llm_manager.schemas.pagination import Page
from llm_manager.schemas.servers import ServerOut
from llm_manager.schemas.status import EventOut, ModelStats, StatusOut
from llm_manager.schemas.usage import UsageOut
from llm_manager.schemas.verify import RequirementOut, VerifyOut

router = APIRouter(prefix="/api/read", tags=["read-only"], dependencies=[Depends(access_principal)])


@router.get("/status")
async def read_status(container: ContainerDep) -> StatusOut:
    """Live model states, GPU holders, counters and recent events."""
    return await status_snapshot(container)


@router.get("/models")
async def read_models(
    container: ContainerDep,
    paging: PageDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> Page[ModelOut]:
    """One page of registered models with their live state."""
    return await model_page(container, paging, q)


@router.get("/servers")
async def read_servers(container: ContainerDep) -> list[ServerOut]:
    """Every server with the models placed on it."""
    return await container.servers.list()


@router.get("/servers/{name}/load")
async def read_server_load(name: str, container: ContainerDep) -> HostOut:
    """GPU, memory and disk figures of a server, asked from its agent now."""
    return await container.containers.host(name)


@router.get("/servers/{name}/check")
async def read_server_check(name: str, container: ContainerDep) -> VerifyOut:
    """Run the "Verify this server" checks without recording the result."""
    return await container.verify.inspect(name)


@router.get("/usage")
async def read_usage(
    container: ContainerDep, days: Annotated[int, Query(ge=1, le=730)] = 7
) -> UsageOut:
    """Requests and tokens over the last ``days`` days, by day, by API key label and by model."""
    return await container.usage.overview(days)


@router.get("/stats")
async def read_stats(
    container: ContainerDep,
    paging: PageDep,
    hours: Annotated[int, Query(ge=1, le=720)] = 24,
) -> Page[ModelStats]:
    """Requests, errors and latency per model over the last ``hours``."""
    models, total = await container.stats.per_model(
        hours, offset=paging.offset, limit=paging.page_size
    )
    return Page.of(models, total, paging.page, paging.page_size)


@router.get("/events")
async def read_events(
    container: ContainerDep,
    paging: PageDep,
    model: Annotated[str | None, Query(max_length=100)] = None,
) -> Page[EventOut]:
    """Past wake, sleep and failure events, newest first."""
    items, total = await container.stats.events_page(
        model=model, kind=None, offset=paging.offset, limit=paging.page_size
    )
    return Page.of(items, total, paging.page, paging.page_size)


@router.get("/requirements")
async def read_requirements() -> list[RequirementOut]:
    """What a GPU server needs."""
    return [RequirementOut(id=r.id, title=r.title, text=r.text) for r in REQUIREMENTS]
