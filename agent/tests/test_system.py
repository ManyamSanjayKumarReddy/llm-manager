"""What the agent says about the machine's software, for "Verify this server"."""

import httpx

from tests.fakes import FakeDocker
from wakeful_agent.docker import parse_runtimes
from wakeful_agent.host import parse_cuda_version, parse_os_release

SMI_HEADER = """\
| NVIDIA-SMI 570.133.20             Driver Version: 570.133.20     CUDA Version: 12.8     |
"""


def test_the_cuda_version_is_read_from_the_nvidia_smi_header() -> None:
    assert parse_cuda_version(SMI_HEADER) == "12.8"
    assert parse_cuda_version("no gpus here") is None


def test_the_os_name_is_read_from_os_release() -> None:
    text = 'NAME="Ubuntu"\nPRETTY_NAME="Ubuntu 24.04.1 LTS"\nVERSION_ID="24.04"\n'
    assert parse_os_release(text) == "Ubuntu 24.04.1 LTS"
    assert parse_os_release("ID=arch\n") is None


def test_docker_runtimes_are_read_from_docker_info() -> None:
    assert parse_runtimes(
        '{"nvidia":{"path":"nvidia-container-runtime"},"runc":{"path":"runc"}}'
    ) == [
        "nvidia",
        "runc",
    ]
    assert parse_runtimes("") == []
    assert parse_runtimes("not json") == []
    assert parse_runtimes("[1, 2]") == []


async def test_system_reports_the_software_and_whether_the_image_is_here(
    client: httpx.AsyncClient, docker: FakeDocker
) -> None:
    present = await client.get("/system", params={"image": "vllm/vllm-openai:v0.10.1"})
    assert present.status_code == 200, present.text
    body = present.json()
    assert body["os_name"] == "Ubuntu 24.04.1 LTS"
    assert body["docker_runtimes"] == ["runc", "nvidia"]
    assert body["driver_version"] == "570.133.20"
    assert body["cuda_version"] == "12.8"
    assert body["hub_reachable"] is True
    assert body["image_present"] is True
    docker.images.clear()
    assert (await client.get("/system", params={"image": "vllm/vllm-openai:v0.10.1"})).json()[
        "image_present"
    ] is False
    assert (await client.get("/system")).json()["image_present"] is None


async def test_system_refuses_an_image_that_is_not_allowed(client: httpx.AsyncClient) -> None:
    refused = await client.get("/system", params={"image": "evil/image:1"})
    assert refused.status_code == 422
    assert (await client.get("/system", params={"image": "-v"})).status_code == 422
