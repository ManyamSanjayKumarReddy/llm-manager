"""Database tables.

Secrets are never stored: passwords are argon2id hashes, and session tokens and API keys
are stored as SHA-256 digests (the plain token is shown to its owner once).
"""

from enum import StrEnum
from typing import ClassVar

from tortoise import fields, timezone
from tortoise.models import Model


class Role(StrEnum):
    """What a dashboard user may do."""

    ADMIN = "admin"  # everything, including users and API keys
    VIEWER = "viewer"  # read-only dashboard


class User(Model):
    """A person who may log in to the dashboard. Created by an admin; no self-registration."""

    id = fields.UUIDField(primary_key=True)
    username = fields.CharField(max_length=64, unique=True)
    password_hash = fields.TextField()
    role = fields.CharEnumField(Role, max_length=16)
    is_active = fields.BooleanField(default=True)
    failed_attempts = fields.IntField(default=0)
    locked_until = fields.DatetimeField(null=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    last_login_at = fields.DatetimeField(null=True)
    password_changed_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        """Table options."""

        table = "users"


class Session(Model):
    """A browser login session."""

    id = fields.UUIDField(primary_key=True)
    user: fields.ForeignKeyRelation[User] = fields.ForeignKeyField(
        "models.User", related_name="sessions", on_delete=fields.CASCADE
    )
    token_hash = fields.CharField(max_length=64, unique=True)
    csrf_token = fields.CharField(max_length=64)
    created_at = fields.DatetimeField(auto_now_add=True)
    last_seen_at = fields.DatetimeField(auto_now_add=True)
    expires_at = fields.DatetimeField(db_index=True)
    ip = fields.CharField(max_length=64, null=True)
    user_agent = fields.CharField(max_length=300, null=True)

    class Meta:
        """Table options."""

        table = "sessions"


class ApiKey(Model):
    """A credential for programs calling ``/v1/*``."""

    id = fields.UUIDField(primary_key=True)
    label = fields.CharField(max_length=100)
    prefix = fields.CharField(max_length=16)  # first characters, to recognise a key
    key_hash = fields.CharField(max_length=64, unique=True)
    created_by: fields.ForeignKeyNullableRelation[User] = fields.ForeignKeyField(
        "models.User", related_name="api_keys", null=True, on_delete=fields.SET_NULL
    )
    created_at = fields.DatetimeField(auto_now_add=True)
    last_used_at = fields.DatetimeField(null=True)
    revoked_at = fields.DatetimeField(null=True)
    allowed_models: list[str] | None = fields.JSONField[list[str]](null=True)  # None = all
    rpm_limit = fields.IntField(null=True)  # None = unlimited
    sealed_token: str | None = fields.TextField(
        null=True
    )  # the token, encrypted (see core/vault.py)

    class Meta:
        """Table options."""

        table = "api_keys"


class AccessToken(Model):
    """A read-only credential for a program such as the MCP server (``/api/read``)."""

    id = fields.UUIDField(primary_key=True)
    label = fields.CharField(max_length=100)
    prefix = fields.CharField(max_length=16)  # first characters, to recognise a token
    token_hash = fields.CharField(max_length=64, unique=True)
    # Removing the person removes their tokens; None = made on the command line.
    created_by: fields.ForeignKeyNullableRelation[User] = fields.ForeignKeyField(
        "models.User", related_name="access_tokens", null=True, on_delete=fields.CASCADE
    )
    created_at = fields.DatetimeField(auto_now_add=True)
    last_used_at = fields.DatetimeField(null=True)
    revoked_at = fields.DatetimeField(null=True)

    class Meta:
        """Table options."""

        table = "access_tokens"


class RequestLog(Model):
    """One proxied request (no prompts or responses are stored)."""

    id = fields.BigIntField(primary_key=True)
    ts = fields.DatetimeField(auto_now_add=True, db_index=True)
    model = fields.CharField(max_length=100)
    api_key: fields.ForeignKeyNullableRelation[ApiKey] = fields.ForeignKeyField(
        "models.ApiKey", related_name="requests", null=True, on_delete=fields.SET_NULL
    )
    status = fields.IntField()
    duration_ms = fields.IntField()
    queue_wait_ms = fields.IntField()
    prompt_tokens = fields.IntField(default=0)
    completion_tokens = fields.IntField(default=0)
    # Of the prompt, found in vLLM's prefix cache; NULL when vLLM did not say (it needs
    # --enable-prompt-tokens-details).
    cached_tokens = fields.IntField(null=True)
    ttft_ms = fields.IntField(null=True)  # streams only: model's time to first output
    gen_ms = fields.IntField(null=True)  # streams only: first output to last

    class Meta:
        """Table options."""

        table = "request_log"
        indexes: ClassVar = [("model", "ts")]


class UsageDaily(Model):
    """Requests and tokens per day, API key and model. Outlives the request log."""

    id = fields.BigIntField(primary_key=True)
    day = fields.DateField(db_index=True)  # UTC
    api_key_id = fields.UUIDField(db_index=True)
    model = fields.CharField(max_length=100)
    requests = fields.BigIntField(default=0)
    errors = fields.BigIntField(default=0)
    prompt_tokens = fields.BigIntField(default=0)
    completion_tokens = fields.BigIntField(default=0)
    cached_tokens = fields.BigIntField(default=0)  # prompt tokens found in vLLM's prefix cache
    # The prompt tokens of the requests that said how many were cached: the rest is unknown.
    cache_checked_tokens = fields.BigIntField(default=0)

    class Meta:
        """Table options."""

        table = "usage_daily"
        unique_together: ClassVar = [("day", "api_key_id", "model")]


class GpuTimeHourly(Model):
    """GPU time per hour and model. Outlives the request log."""

    id = fields.BigIntField(primary_key=True)
    hour = fields.DatetimeField(db_index=True)  # the start of the hour, UTC
    model = fields.CharField(max_length=100)
    awake_ms = fields.BigIntField(default=0)  # holding its GPUs
    busy_ms = fields.BigIntField(default=0)  # ... with a request running
    gpu_ms = fields.BigIntField(default=0)  # awake, times the number of GPUs
    busy_gpu_ms = fields.BigIntField(default=0)

    class Meta:
        """Table options."""

        table = "gpu_time_hourly"
        unique_together: ClassVar = [("hour", "model")]


class Event(Model):
    """A wake/sleep/failure event of the router."""

    id = fields.BigIntField(primary_key=True)
    ts = fields.DatetimeField(default=timezone.now, db_index=True)
    model = fields.CharField(max_length=100, null=True)
    kind = fields.CharField(max_length=40)
    detail = fields.TextField(default="")

    class Meta:
        """Table options."""

        table = "events"


class AuditLog(Model):
    """Who did what: logins, user changes, API key changes."""

    id = fields.BigIntField(primary_key=True)
    ts = fields.DatetimeField(auto_now_add=True, db_index=True)
    actor = fields.CharField(max_length=100)
    action = fields.CharField(max_length=60)
    target = fields.CharField(max_length=200, null=True)
    ip = fields.CharField(max_length=64, null=True)
    detail = fields.TextField(null=True)

    class Meta:
        """Table options."""

        table = "audit_log"


class Server(Model):
    """A machine with GPUs that runs vLLM containers. Models are placed on one."""

    id = fields.UUIDField(primary_key=True)
    name = fields.CharField(max_length=64, unique=True)
    gpu_count = fields.IntField()
    gpu_type = fields.CharField(max_length=100, null=True)  # free text, e.g. "2x RTX 4060 Ti 16 GB"
    # The Wakeful agent on this machine (optional): lets admins control its containers.
    agent_url = fields.CharField(max_length=300, null=True)
    # The agent's bearer token. Sent as-is, so it cannot be hashed; the API never returns it.
    agent_token: str | None = fields.TextField(null=True)
    # Servers whose agent connects out (no open port needed): SHA-256 of its enrollment token.
    # While set, every call to the server goes down that connection instead of to an address.
    tunnel_token_hash = fields.CharField(max_length=64, null=True, unique=True)
    tunnel_last_seen = fields.DatetimeField(null=True)
    # When "Verify this server" last passed (no failures); None = never, or it failed since.
    verified_at = fields.DatetimeField(null=True)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        """Table options."""

        table = "servers"


class ManagedModel(Model):
    """A vLLM container the router manages. Registered from the dashboard."""

    id = fields.UUIDField(primary_key=True)
    name = fields.CharField(max_length=64, unique=True)
    server: fields.ForeignKeyRelation[Server] = fields.ForeignKeyField(
        "models.Server", related_name="models", on_delete=fields.RESTRICT
    )
    url = fields.CharField(max_length=300)
    served_name = fields.CharField(max_length=200, null=True)
    gpus = fields.JSONField[list[int]]()
    idle_minutes = fields.FloatField(default=10.0)
    priority = fields.IntField(default=0)
    # The container's own API key. The router must send it as-is, so it cannot be hashed; the
    # API never returns it (see ModelOut.has_api_key).
    backend_api_key: str | None = fields.TextField(null=True)
    # The container (on the server's agent) that backs this model, so the dashboard can start,
    # stop and remove it together with the model. Optional: models can be registered by hand.
    container_name = fields.CharField(max_length=64, null=True)
    # A person stopped the container from the dashboard: the scheduler must not restart it by
    # itself (auto-restart), not even after Wakeful restarts. Cleared by start/restart.
    stopped_by_admin = fields.BooleanField(default=False)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        """Table options."""

        table = "managed_models"
        unique_together = (("server", "container_name"),)


class SchedulerSettings(Model):
    """The wake/sleep scheduler's timings, edited by admins. A single row (``id`` is always 1).

    Without a row the environment defaults apply (see ``Settings``).
    """

    id = fields.IntField(primary_key=True, generated=False)
    queue_timeout_s = fields.FloatField()
    wake_timeout_s = fields.FloatField()
    sleep_timeout_s = fields.FloatField()
    min_awake_s = fields.FloatField()
    priority_hold_s = fields.FloatField()
    preempt_after_s = fields.FloatField(null=True)  # None: never stop a running request
    resume_hold_s = fields.FloatField(default=300)  # how long a stopped request waits to run again
    continue_streams = fields.BooleanField(default=False)
    buffer_streams = fields.BooleanField(default=False)
    reaper_interval_s = fields.FloatField()
    sleep_level = fields.IntField()
    auto_restart_max = fields.IntField(default=0)  # 0: never restart a crashed container itself
    alerts_enabled = fields.BooleanField(default=True)
    alert_after_minutes = fields.IntField(default=5)
    alert_webhook_url = fields.CharField(max_length=500, null=True)
    updated_at = fields.DatetimeField(auto_now=True)
    updated_by = fields.CharField(max_length=64, null=True)

    class Meta:
        """Table options."""

        table = "scheduler_settings"
