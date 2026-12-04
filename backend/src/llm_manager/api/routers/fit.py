"""Will a model fit on a server? (admins only; nothing is created or changed)."""

from fastapi import APIRouter

from llm_manager.api.deps import AdminDep, ContainerDep
from llm_manager.schemas.fit import FitOut, FitRequest

router = APIRouter(prefix="/api/servers/{server}", tags=["containers"])


@router.post("/fit")
async def check_fit(server: str, body: FitRequest, _: AdminDep, container: ContainerDep) -> FitOut:
    """Whether a model with these settings fits on the server's GPU and in its RAM."""
    return await container.fit.check(server, body)
