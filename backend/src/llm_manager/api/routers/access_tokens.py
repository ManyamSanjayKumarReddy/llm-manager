"""Access token administration (admins only)."""

from uuid import UUID

from fastapi import APIRouter, Request, status

from llm_manager.api.deps import AdminDep, ContainerDep, client_ip
from llm_manager.db.models import User
from llm_manager.schemas.access_tokens import AccessTokenCreate, AccessTokenCreated, AccessTokenOut

router = APIRouter(prefix="/api/access-tokens", tags=["access tokens"])


@router.get("")
async def list_tokens(_: AdminDep, container: ContainerDep) -> list[AccessTokenOut]:
    """Every access token, newest first (never the tokens themselves)."""
    rows = await container.access_tokens.list_all()
    return [
        AccessTokenOut.from_row(r, r.created_by.username if r.created_by else None) for r in rows
    ]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_token(
    body: AccessTokenCreate, request: Request, admin: AdminDep, container: ContainerDep
) -> AccessTokenCreated:
    """Create a read-only token. It is in this response only; it cannot be shown again."""
    creator = await User.get(id=admin.user_id)
    row, token = await container.access_tokens.create(
        body.label, created_by=creator, actor=admin.username, ip=client_ip(request, container)
    )
    shown = AccessTokenOut.from_row(row, admin.username)
    return AccessTokenCreated(**shown.model_dump(), token=token)


@router.delete("/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_token(
    token_id: UUID, request: Request, admin: AdminDep, container: ContainerDep
) -> None:
    """Revoke a token; it stops working immediately."""
    await container.access_tokens.revoke(
        token_id, actor=admin.username, ip=client_ip(request, container)
    )
