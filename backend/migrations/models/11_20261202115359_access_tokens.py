from tortoise import BaseDBAsyncClient

RUN_IN_TRANSACTION = True


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        CREATE TABLE IF NOT EXISTS "access_tokens" (
    "id" UUID NOT NULL PRIMARY KEY,
    "label" VARCHAR(100) NOT NULL,
    "prefix" VARCHAR(16) NOT NULL,
    "token_hash" VARCHAR(64) NOT NULL UNIQUE,
    "created_at" TIMESTAMPTZ NOT NULL,
    "last_used_at" TIMESTAMPTZ,
    "revoked_at" TIMESTAMPTZ,
    "created_by_id" UUID REFERENCES "users" ("id") ON DELETE CASCADE
);
COMMENT ON TABLE "access_tokens" IS 'A read-only credential for a program such as the MCP server (``/api/read``).';"""


async def downgrade(db: BaseDBAsyncClient) -> str:
    return """
        DROP TABLE IF EXISTS "access_tokens";"""


MODELS_STATE = (
    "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"
)
