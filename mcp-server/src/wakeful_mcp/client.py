"""Reading from Wakeful's ``/api/read`` with an access token."""

import ssl
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
_TIMEOUT_S = 120.0  # checking a server asks its agent, which can take a while


class ConfigError(Exception):
    """The environment does not say how to reach Wakeful."""


class WakefulError(Exception):
    """Wakeful could not be asked, or refused. The message is meant to be read by a person."""


@dataclass(frozen=True)
class Config:
    """Where Wakeful is and how to prove who is asking."""

    url: str
    token: str
    ca_file: str | None = None


def config_from_env(env: Mapping[str, str]) -> Config:
    """``WAKEFUL_URL``, ``WAKEFUL_TOKEN`` and optionally ``WAKEFUL_CA_FILE``."""
    url = env.get("WAKEFUL_URL", "").strip().rstrip("/")
    token = env.get("WAKEFUL_TOKEN", "").strip()
    if not url or not token:
        raise ConfigError("set WAKEFUL_URL (the dashboard's address) and WAKEFUL_TOKEN")
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ConfigError("WAKEFUL_URL must look like https://wakeful.example.com")
    if parts.scheme == "http" and parts.hostname not in _LOCAL_HOSTS:
        raise ConfigError("WAKEFUL_URL must use https (http only for localhost): the token")
    if not token.startswith("wka_"):
        raise ConfigError(
            "WAKEFUL_TOKEN must be an access token (starts with wka_), not an API key"
        )
    return Config(url, token, env.get("WAKEFUL_CA_FILE", "").strip() or None)


def _detail(response: httpx.Response) -> str:
    try:
        return str(response.json()["detail"])
    except (ValueError, KeyError, TypeError):
        return response.reason_phrase


class Wakeful:
    """GETs under ``/api/read``. There is deliberately no way to send anything else."""

    def __init__(self, config: Config, transport: httpx.AsyncBaseTransport | None = None) -> None:
        verify: ssl.SSLContext | bool = True
        if config.ca_file:
            try:
                verify = ssl.create_default_context(cafile=config.ca_file)
            except OSError as error:
                raise ConfigError(f"cannot read WAKEFUL_CA_FILE: {error}") from error
        self._http = httpx.AsyncClient(
            base_url=f"{config.url}/api/read/",
            headers={"Authorization": f"Bearer {config.token}"},
            timeout=_TIMEOUT_S,
            verify=verify,
            transport=transport,
            follow_redirects=False,  # never carry the token somewhere else
        )

    async def aclose(self) -> None:
        """Let go of the connection."""
        await self._http.aclose()

    async def get(self, path: str, params: Mapping[str, str | int] | None = None) -> Any:
        """The JSON at ``/api/read/<path>``."""
        try:
            response = await self._http.get(path, params=dict(params or {}))
        except httpx.HTTPError as error:
            raise WakefulError(
                f"cannot reach Wakeful ({type(error).__name__}). Check WAKEFUL_URL, and for a "
                "self-signed certificate set WAKEFUL_CA_FILE."
            ) from error
        if response.status_code == httpx.codes.UNAUTHORIZED:
            raise WakefulError(
                "Wakeful refused the token: it is wrong, revoked, or its maker is no longer "
                "an admin."
            )
        if not response.is_success:
            raise WakefulError(f"Wakeful answered {response.status_code}: {_detail(response)}")
        return response.json()
