"""Access token schemas."""

from datetime import datetime
from uuid import UUID

from pydantic import Field

from llm_manager.db.models import AccessToken
from llm_manager.schemas.base import RequestSchema, ResponseSchema


class AccessTokenCreate(RequestSchema):
    """Create a read-only token for a program such as the MCP server."""

    label: str = Field(min_length=1, max_length=100)


class AccessTokenOut(ResponseSchema):
    """A token as listed: never contains the token itself."""

    id: UUID
    label: str
    prefix: str
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None
    created_by: str | None

    @classmethod
    def from_row(cls, row: AccessToken, created_by: str | None) -> "AccessTokenOut":
        """Build from an ORM row and the username of its creator."""
        return cls(
            id=row.id,
            label=row.label,
            prefix=row.prefix,
            created_at=row.created_at,
            last_used_at=row.last_used_at,
            revoked_at=row.revoked_at,
            created_by=created_by,
        )


class AccessTokenCreated(AccessTokenOut):
    """The only response that ever contains the token."""

    token: str
