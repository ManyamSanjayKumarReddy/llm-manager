"""Access tokens: what a program such as the MCP server uses to read Wakeful's state.

They are separate from API keys on purpose. An API key calls models (``/v1``) and nothing else;
an access token reads the dashboard's data (``/api/read``) and nothing else: it cannot call a
model, change anything, or see people, keys or the audit trail. Only SHA-256 digests are stored.
A token made by an admin stops working when that person is deactivated, loses the admin role or
is removed.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from uuid import UUID

from llm_manager.core import security
from llm_manager.core.errors import InvalidInputError, NotFoundError
from llm_manager.db.models import AccessToken, Role, User
from llm_manager.services.audit import AuditService

ACCESS_PREFIX = "wka_"
_PREFIX_SHOWN = 10  # characters of the token kept for recognition
_MAX_TOKEN_LENGTH = 200
_TOUCH_INTERVAL_S = 60.0  # update last_used_at at most this often per token


@dataclass(frozen=True)
class AccessPrincipal:
    """The program behind a valid access token."""

    id: UUID
    label: str


class AccessTokenService:
    """Creates, verifies and revokes access tokens."""

    def __init__(self, audit: AuditService) -> None:
        self._audit = audit
        self._last_touched: dict[UUID, float] = {}

    async def create(
        self, label: str, *, created_by: User | None, actor: str, ip: str | None = None
    ) -> tuple[AccessToken, str]:
        """Create a token. The plain text is returned once and never stored."""
        label = label.strip()
        if not label:
            raise InvalidInputError("label must not be empty")
        token = security.new_token(ACCESS_PREFIX)
        row = await AccessToken.create(
            label=label,
            prefix=token[:_PREFIX_SHOWN],
            token_hash=security.digest(token),
            created_by=created_by,
        )
        await self._audit.record(actor, "token.create", target=label, ip=ip, detail=row.prefix)
        return row, token

    async def authenticate(self, token: str | None) -> AccessPrincipal | None:
        """Return the principal for a token that still works, else None."""
        if not token or not token.startswith(ACCESS_PREFIX) or len(token) > _MAX_TOKEN_LENGTH:
            return None
        row = (
            await AccessToken.filter(token_hash=security.digest(token), revoked_at__isnull=True)
            .select_related("created_by")
            .first()
        )
        if row is None:
            return None
        owner: User | None = row.created_by
        if owner is not None and (not owner.is_active or owner.role is not Role.ADMIN):
            return None
        if monotonic() - self._last_touched.get(row.id, 0.0) > _TOUCH_INTERVAL_S:
            self._last_touched[row.id] = monotonic()
            await AccessToken.filter(id=row.id).update(last_used_at=datetime.now(UTC))
        return AccessPrincipal(row.id, row.label)

    async def list_all(self) -> list[AccessToken]:
        """Every token, newest first, with its creator loaded."""
        return await AccessToken.all().order_by("-created_at", "-id").select_related("created_by")

    async def revoke(self, token_id: UUID, *, actor: str, ip: str | None) -> None:
        """Revoke a token. It stops working immediately."""
        row = await AccessToken.filter(id=token_id, revoked_at__isnull=True).first()
        if row is None:
            raise NotFoundError("token not found or already revoked")
        row.revoked_at = datetime.now(UTC)
        await row.save(update_fields=["revoked_at"])
        await self._audit.record(actor, "token.revoke", target=row.label, ip=ip)
