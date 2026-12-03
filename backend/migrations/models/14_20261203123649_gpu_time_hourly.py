from tortoise import BaseDBAsyncClient

RUN_IN_TRANSACTION = True


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        CREATE TABLE IF NOT EXISTS "gpu_time_hourly" (
    "id" BIGSERIAL NOT NULL PRIMARY KEY,
    "hour" TIMESTAMPTZ NOT NULL,
    "model" VARCHAR(100) NOT NULL,
    "awake_ms" BIGINT NOT NULL,
    "busy_ms" BIGINT NOT NULL,
    "gpu_ms" BIGINT NOT NULL,
    "busy_gpu_ms" BIGINT NOT NULL,
    CONSTRAINT "uid_gpu_time_ho_hour_8f6a77" UNIQUE ("hour", "model")
);
CREATE INDEX IF NOT EXISTS "idx_gpu_time_ho_hour_6b622f" ON "gpu_time_hourly" ("hour");
COMMENT ON TABLE "gpu_time_hourly" IS 'GPU time per hour and model. Outlives the request log.';
        -- keep what was counted: a day's time goes into its first hour
        INSERT INTO "gpu_time_hourly" ("hour", "model", "awake_ms", "busy_ms", "gpu_ms", "busy_gpu_ms")
        SELECT "day"::timestamp AT TIME ZONE 'UTC', "model", "awake_ms", "busy_ms", "gpu_ms", "busy_gpu_ms"
        FROM "gpu_time_daily";
        DROP TABLE IF EXISTS "gpu_time_daily";"""


async def downgrade(db: BaseDBAsyncClient) -> str:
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
        INSERT INTO "gpu_time_daily" ("day", "model", "awake_ms", "busy_ms", "gpu_ms", "busy_gpu_ms")
        SELECT ("hour" AT TIME ZONE 'UTC')::date, "model", SUM("awake_ms"), SUM("busy_ms"), SUM("gpu_ms"), SUM("busy_gpu_ms")
        FROM "gpu_time_hourly" GROUP BY 1, 2;
        DROP TABLE IF EXISTS "gpu_time_hourly";"""


MODELS_STATE = (
    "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"
)
