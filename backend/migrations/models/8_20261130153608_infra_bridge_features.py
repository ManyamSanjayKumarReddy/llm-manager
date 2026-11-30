from tortoise import BaseDBAsyncClient

RUN_IN_TRANSACTION = True


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        ALTER TABLE "scheduler_settings" ADD "resume_hold_s" DOUBLE PRECISION NOT NULL DEFAULT 300;
        ALTER TABLE "scheduler_settings" ADD "continue_streams" BOOL NOT NULL DEFAULT False;
        ALTER TABLE "scheduler_settings" ADD "buffer_streams" BOOL NOT NULL DEFAULT False;
        ALTER TABLE "scheduler_settings" ADD "auto_restart_max" INT NOT NULL DEFAULT 0;
        ALTER TABLE "scheduler_settings" ADD "alerts_enabled" BOOL NOT NULL DEFAULT True;
        ALTER TABLE "scheduler_settings" ADD "alert_after_minutes" INT NOT NULL DEFAULT 5;
        ALTER TABLE "scheduler_settings" ADD "alert_webhook_url" VARCHAR(500);"""


async def downgrade(db: BaseDBAsyncClient) -> str:
    return """
        ALTER TABLE "scheduler_settings" DROP COLUMN "resume_hold_s";
        ALTER TABLE "scheduler_settings" DROP COLUMN "continue_streams";
        ALTER TABLE "scheduler_settings" DROP COLUMN "buffer_streams";
        ALTER TABLE "scheduler_settings" DROP COLUMN "auto_restart_max";
        ALTER TABLE "scheduler_settings" DROP COLUMN "alerts_enabled";
        ALTER TABLE "scheduler_settings" DROP COLUMN "alert_after_minutes";
        ALTER TABLE "scheduler_settings" DROP COLUMN "alert_webhook_url";"""


MODELS_STATE = (
    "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"
    "To4Oyld9Z+/B8cbt45"
)
