from tortoise import BaseDBAsyncClient

RUN_IN_TRANSACTION = True


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        CREATE TABLE IF NOT EXISTS "gpu_time_daily" (
    "id" BIGSERIAL NOT NULL PRIMARY KEY,
    "day" DATE NOT NULL,
    "model" VARCHAR(100) NOT NULL,
    "awake_ms" BIGINT NOT NULL,
    "busy_ms" BIGINT NOT NULL,
    "gpu_ms" BIGINT NOT NULL,
    "busy_gpu_ms" BIGINT NOT NULL,
    CONSTRAINT "uid_gpu_time_da_day_8b3216" UNIQUE ("day", "model")
);
CREATE INDEX IF NOT EXISTS "idx_gpu_time_da_day_917a0a" ON "gpu_time_daily" ("day");
COMMENT ON TABLE "gpu_time_daily" IS 'GPU time per day and model. Outlives the request log.';"""


async def downgrade(db: BaseDBAsyncClient) -> str:
    return """
        DROP TABLE IF EXISTS "gpu_time_daily";"""


MODELS_STATE = (
    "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"
)
