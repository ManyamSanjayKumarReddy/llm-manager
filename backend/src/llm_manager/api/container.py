"""The object graph shared by every request, stored on ``app.state``."""

from dataclasses import dataclass

import httpx

from llm_manager.core.settings import Settings
from llm_manager.core.vault import Vault
from llm_manager.engine import Manager
from llm_manager.services.access_tokens import AccessTokenService
from llm_manager.services.api_keys import ApiKeyService
from llm_manager.services.audit import AuditService
from llm_manager.services.containers import ContainerService
from llm_manager.services.fit import FitService
from llm_manager.services.login import LoginService
from llm_manager.services.model_files import ModelFilesReader
from llm_manager.services.models import ModelService
from llm_manager.services.overview import OverviewService
from llm_manager.services.recorder import Recorder
from llm_manager.services.scheduler_settings import SchedulerSettingsService
from llm_manager.services.servers import ServerService
from llm_manager.services.sessions import SessionService
from llm_manager.services.stats import StatsService
from llm_manager.services.tunnel import Hub
from llm_manager.services.usage import UsageService
from llm_manager.services.users import UserService
from llm_manager.services.verify import VerifyService


@dataclass
class Container:
    """Everything the routers need, built once at startup."""

    settings: Settings
    manager: Manager
    http: httpx.AsyncClient
    hub: Hub
    audit: AuditService
    sessions: SessionService
    login: LoginService
    users: UserService
    servers: ServerService
    models: ModelService
    containers: ContainerService
    fit: FitService
    verify: VerifyService
    access_tokens: AccessTokenService
    api_keys: ApiKeyService
    stats: StatsService
    usage: UsageService
    overview: OverviewService
    scheduler_settings: SchedulerSettingsService
    recorder: Recorder


def build_container(
    settings: Settings, manager: Manager, http: httpx.AsyncClient, hub: Hub
) -> Container:
    """Wire the services together."""
    audit = AuditService()
    models = ModelService(manager, audit, http)
    containers = ContainerService(manager, models, audit, http)
    sessions = SessionService(settings)
    return Container(
        settings=settings,
        manager=manager,
        http=http,
        hub=hub,
        audit=audit,
        sessions=sessions,
        login=LoginService(settings, sessions, audit),
        users=UserService(settings, audit, sessions),
        servers=ServerService(audit, hub),
        models=models,
        containers=containers,
        fit=FitService(manager, containers, ModelFilesReader(http)),
        verify=VerifyService(containers, audit, settings.vllm_image),
        access_tokens=AccessTokenService(audit),
        api_keys=ApiKeyService(
            audit,
            Vault(
                settings.key_encryption_secret.get_secret_value()
                if settings.key_encryption_secret
                else None
            ),
        ),
        stats=StatsService(),
        usage=UsageService(),
        overview=OverviewService(),
        scheduler_settings=SchedulerSettingsService(
            manager, audit, allow_private_webhook=settings.alert_webhook_allow_private
        ),
        recorder=Recorder(),
    )
