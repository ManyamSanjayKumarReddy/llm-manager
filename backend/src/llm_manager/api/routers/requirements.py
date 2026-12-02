"""What a GPU server needs (admins only): the list that "Verify this server" judges by."""

from fastapi import APIRouter

from llm_manager.api.deps import AdminDep
from llm_manager.core.requirements import REQUIREMENTS
from llm_manager.schemas.verify import RequirementOut

router = APIRouter(prefix="/api/requirements", tags=["servers"])


@router.get("")
async def list_requirements(_: AdminDep) -> list[RequirementOut]:
    """Every requirement, in the order they are shown."""
    return [RequirementOut(id=r.id, title=r.title, text=r.text) for r in REQUIREMENTS]
