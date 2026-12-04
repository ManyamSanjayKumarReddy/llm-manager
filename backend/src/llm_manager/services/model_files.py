"""Reading what a Hugging Face model is made of, without downloading its weights.

A ``.safetensors`` file starts with 8 bytes giving the length of a JSON header that lists every
tensor. Two small ranged requests per file are enough.

The model name is typed in by a person and the router sends the requests, so: the name must look
like a Hugging Face id, requests go to ``huggingface.co`` only, redirects are followed only to
Hugging Face's own file hosts, every answer is read up to a limit, and a token (for gated models)
is sent to ``huggingface.co`` alone and kept nowhere.
"""

import asyncio
import json
import re
import struct
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

from llm_manager.core.errors import InvalidInputError
from llm_manager.core.fit import ModelFiles, Tensor

_HUB = "https://huggingface.co"
_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}")
_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}\.safetensors")
_INDEX = "model.safetensors.index.json"
_FILE_HOSTS = (".huggingface.co", ".hf.co")
_MAX_FILES = 300
_MAX_JSON = 8 * 1024 * 1024
_MAX_HEADER = 24 * 1024 * 1024
_MAX_REDIRECTS = 5
_PARALLEL = 6
_TIMEOUT_S = 20.0
_TOTAL_S = 60.0
_ATTEMPTS = 3  # a dropped connection is tried again
_RETRY_S = 0.5


def _allowed(url: str) -> bool:
    parts = urlsplit(url)
    host = parts.hostname or ""
    return parts.scheme == "https" and (host == "huggingface.co" or host.endswith(_FILE_HOSTS))


class ModelFilesReader:
    """Fetches ``config.json`` and the tensor list of a model."""

    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http

    async def read(self, model: str, token: str | None = None) -> ModelFiles:
        """The files of ``model``.

        Raises:
            InvalidInputError: not a model id, not found, gated without a usable token, or the
                files cannot be understood.
        """
        if not _MODEL.fullmatch(model) or ".." in model:
            raise InvalidInputError("the model must be a Hugging Face id such as org/name")
        try:
            async with asyncio.timeout(_TOTAL_S):
                return await self._read(model, token)
        except TimeoutError as error:
            raise InvalidInputError("Hugging Face took too long to answer") from error

    async def _read(self, model: str, token: str | None) -> ModelFiles:
        listing = await self._json(f"{_HUB}/api/models/{model}/tree/main", token)
        if not isinstance(listing, list):
            raise InvalidInputError("Hugging Face sent an unexpected file list")
        paths = {str(f.get("path", "")) for f in listing if isinstance(f, dict)}
        config = await self._json(f"{_HUB}/{model}/resolve/main/config.json", token)
        if not isinstance(config, dict):
            raise InvalidInputError("config.json is not what was expected")
        names = await self._weight_files(model, paths, token)
        gate = asyncio.Semaphore(_PARALLEL)

        async def header(name: str) -> list[Tensor]:
            async with gate:
                return await self._tensors(f"{_HUB}/{model}/resolve/main/{name}", token)

        try:
            async with asyncio.TaskGroup() as group:  # one failure stops the other downloads
                tasks = [group.create_task(header(n)) for n in names]
        except* InvalidInputError as failed:
            raise failed.exceptions[0] from None
        return ModelFiles(model, config, [t for task in tasks for t in task.result()])

    async def _weight_files(self, model: str, paths: set[str], token: str | None) -> list[str]:
        """The files vLLM would load: those the index names, else the top-level weight files."""
        if _INDEX in paths:
            index = await self._json(f"{_HUB}/{model}/resolve/main/{_INDEX}", token)
            weight_map = index.get("weight_map") if isinstance(index, dict) else None
            if not isinstance(weight_map, dict):
                raise InvalidInputError("the weight index of this model cannot be read")
            names = {str(v) for v in weight_map.values()}
        else:
            names = {p for p in paths if p.endswith(".safetensors")}
        if not names:
            raise InvalidInputError("this model has no .safetensors weights")
        if len(names) > _MAX_FILES or not all(_FILE.fullmatch(n) for n in names):
            raise InvalidInputError("the weight files of this model cannot be read")
        return sorted(names)

    async def _tensors(self, url: str, token: str | None) -> list[Tensor]:
        start = await self._fetch(url, token, (0, 7), 8)
        if len(start) != 8:
            raise InvalidInputError("a weight file is too short")
        length = struct.unpack("<Q", start)[0]
        if not 0 < length <= _MAX_HEADER:
            raise InvalidInputError("a weight file has an unusable header")
        raw = await self._fetch(url, token, (8, 7 + length), length)
        try:
            header = json.loads(raw)
            return [self._tensor(n, e) for n, e in header.items() if n != "__metadata__"]
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
            raise InvalidInputError("a weight file has an unreadable header") from error

    @staticmethod
    def _tensor(name: str, entry: Any) -> Tensor:
        begin, end = (int(v) for v in entry["data_offsets"])
        if not 0 <= begin <= end:
            raise ValueError(name)
        return Tensor(name, end - begin)

    async def _json(self, url: str, token: str | None) -> Any:
        raw = await self._fetch(url, token, None, _MAX_JSON)
        try:
            return json.loads(raw)
        except (ValueError, RecursionError) as error:
            raise InvalidInputError("Hugging Face sent something that is not JSON") from error

    async def _fetch(
        self, url: str, token: str | None, span: tuple[int, int] | None, limit: int
    ) -> bytes:
        for attempt in range(1, _ATTEMPTS):
            try:
                return await self._once(url, token, span, limit)
            except httpx.TransportError:
                await asyncio.sleep(_RETRY_S * attempt)
        try:
            return await self._once(url, token, span, limit)
        except httpx.HTTPError as error:
            raise InvalidInputError("Hugging Face could not be reached") from error

    async def _once(
        self, url: str, token: str | None, span: tuple[int, int] | None, limit: int
    ) -> bytes:
        for _ in range(_MAX_REDIRECTS + 1):
            if not _allowed(url):
                raise InvalidInputError("Hugging Face redirected somewhere unexpected")
            headers = {"User-Agent": "model-files-reader", "Accept-Encoding": "identity"}
            if span is not None:
                headers["Range"] = f"bytes={span[0]}-{span[1]}"
            if token and urlsplit(url).hostname == "huggingface.co":
                headers["Authorization"] = f"Bearer {token}"
            async with self._http.stream(
                "GET", url, headers=headers, timeout=_TIMEOUT_S, follow_redirects=False
            ) as reply:
                if reply.is_redirect:
                    url = urljoin(url, reply.headers.get("location", ""))
                    continue
                self._refuse(reply.status_code, ranged=span is not None)
                data = bytearray()
                async for chunk in reply.aiter_bytes():
                    data += chunk
                    if len(data) > limit:
                        raise InvalidInputError("Hugging Face sent more than expected")
                return bytes(data)
        raise InvalidInputError("Hugging Face redirected too many times")

    @staticmethod
    def _refuse(status: int, *, ranged: bool) -> None:
        if status in (401, 403):
            raise InvalidInputError(
                "this model is private, gated or does not exist; give a Hugging Face token "
                "that may read it"
            )
        if status == 404:
            raise InvalidInputError("no such model or file on Hugging Face")
        if status != (206 if ranged else 200):
            raise InvalidInputError(f"Hugging Face answered with HTTP {status}")
