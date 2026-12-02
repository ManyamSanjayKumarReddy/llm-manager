"""The installer on a server that lacks Docker, the NVIDIA driver or the container toolkit.

The served script runs for real, as bash reading it on stdin, against stand-in system commands that
only write down how they were called. Nothing is installed on the machine running the tests.
"""

import asyncio
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path

from tests.conftest import StackFactory

TOKEN = "wkt_" + "x" * 43
REAL = (
    "bash", "cat", "chmod", "cp", "cut", "grep", "head", "mkdir",
    "rm", "sed", "seq", "sh", "tail", "touch",
)  # fmt: skip

DOCKER = """
case "$1" in
  info)
    case "$*" in
      *Runtimes*) [ -f "$STATE/runtime" ] && echo '{"nvidia":{}}' || echo '{}' ;;
    esac ;;
  ps) [ -f "$STATE/running" ] && echo abc123 || true ;;
  logs) echo "connected to Wakeful" ;;
esac
"""


@dataclass
class Result:
    code: int
    out: str
    calls: str


class Server:
    """A pretend GPU server: a PATH of stand-in commands, and files that say what it has."""

    def __init__(self, root: Path, script: str) -> None:
        self.bin = root / "bin"
        self.state = root / "state"
        self.pci = root / "pci"
        self.calls = root / "calls"
        for folder in (self.bin, self.state, self.pci):
            folder.mkdir()
        self.calls.touch()
        release = root / "os-release"
        release.write_text("ID=ubuntu\n")
        for name in REAL:
            real = shutil.which(name)
            assert real is not None, name
            (self.bin / name).symlink_to(real)
        self.script = script
        for old, new in (
            ('CONF_DIR="/etc/wakeful-agent"', f'CONF_DIR="{root}/conf"'),
            ('PCI_DEVICES="/sys/bus/pci/devices"', f'PCI_DEVICES="{self.pci}"'),
            ('OS_RELEASE="/etc/os-release"', f'OS_RELEASE="{release}"'),
            ("/usr/share/keyrings/", f"{root}/"),
            ("/etc/apt/sources.list.d/", f"{root}/"),
        ):
            assert old in self.script, old
            self.script = self.script.replace(old, new)
        self.cache = root / "cache"
        self.stub("id", "echo 0")
        self.stub("mktemp", f'echo "{root}/download"')
        # get.docker.com: the "download" is a script that makes Docker appear
        appear = f'cp "{self.state}/docker" "{self.bin}/docker"'
        self.stub(
            "curl",
            f'case "$*" in *get.docker.com*) echo \'{appear}\' >"${{@: -1}}" ;; '
            "*) echo data ;; esac",
        )
        self.stub("gpg", "cat >/dev/null")
        self.stub("apt-get", 'case "$*" in *nvidia-driver*) touch "$STATE/driver-package" ;; esac')
        self.stub("nvidia-ctk", 'touch "$STATE/runtime"')
        self.stub("systemctl", "true")
        self.stub("sleep", "true")
        self._write(self.state / "docker", DOCKER)

    def _write(self, path: Path, body: str) -> None:
        log = f'echo "${{0##*/}} $*" >>"{self.calls}"\n'
        path.write_text(f'#!/bin/bash\nSTATE="{self.state}" BIN="{self.bin}"\n{log}{body}\n')
        path.chmod(path.stat().st_mode | stat.S_IXUSR)

    def stub(self, name: str, body: str) -> None:
        self._write(self.bin / name, body)

    def docker(self, *, nvidia: bool = False) -> None:
        self.stub("docker", DOCKER)
        if nvidia:
            (self.state / "runtime").touch()

    def card(self) -> None:
        device = self.pci / "0000:01:00.0"
        device.mkdir()
        (device / "vendor").write_text("0x10de\n")
        (device / "class").write_text("0x030200\n")

    def driver(self, version: str = "580.159.03") -> None:
        self.stub("nvidia-smi", f'case "$*" in *query-gpu*) echo {version} ;; esac')

    async def install(self, *args: str) -> Result:
        bash = self.bin / "bash"
        process = await asyncio.create_subprocess_exec(
            str(bash),
            "-s",
            "--",
            TOKEN,
            "--cache",
            str(self.cache),
            "--no-download",
            *args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env={"PATH": str(self.bin)},
            start_new_session=True,  # no terminal to ask on
        )
        out, _ = await asyncio.wait_for(process.communicate(self.script.encode()), 30)
        assert process.returncode is not None
        return Result(process.returncode, out.decode(), self.calls.read_text())


async def _server(make_stack: StackFactory, tmp_path: Path) -> Server:
    stack = await make_stack()
    response = await stack.anonymous().get("/install-agent.sh", headers={"Host": "w.example.com"})
    return Server(tmp_path, response.text)


async def test_without_a_terminal_or_setup_nothing_is_installed(
    make_stack: StackFactory, tmp_path: Path
) -> None:
    server = await _server(make_stack, tmp_path)
    server.card()
    result = await server.install()
    assert result.code == 1
    for missing in ("- Docker", "- the NVIDIA driver", "- the NVIDIA Container Toolkit"):
        assert missing in result.out
    assert "--setup" in result.out
    assert "apt-get" not in result.calls
    assert "curl" not in result.calls


async def test_setup_installs_everything_and_asks_for_a_reboot(
    make_stack: StackFactory, tmp_path: Path
) -> None:
    server = await _server(make_stack, tmp_path)
    server.card()
    result = await server.install("--setup")
    assert result.code == 3, result.out
    assert "reboot this server" in result.out
    assert "get.docker.com" in result.calls
    assert "install -y nvidia-driver-580-server" in result.calls
    assert "install -y nvidia-container-toolkit" in result.calls
    assert "nvidia-ctk runtime configure --runtime=docker" in result.calls
    assert "systemctl restart docker" in result.calls
    assert "docker run" not in result.calls  # the agent waits for the reboot


async def test_with_a_driver_the_toolkit_is_added_and_the_agent_starts_with_the_gpus(
    make_stack: StackFactory, tmp_path: Path
) -> None:
    server = await _server(make_stack, tmp_path)
    server.docker()
    server.driver()
    (server.state / "running").touch()
    result = await server.install("--setup")
    assert result.code == 0, result.out
    assert "containers running now stop" in result.out
    assert "get.docker.com" not in result.calls
    assert "nvidia-driver" not in result.calls
    assert "--gpus all" in result.calls


async def test_a_complete_server_installs_nothing(make_stack: StackFactory, tmp_path: Path) -> None:
    server = await _server(make_stack, tmp_path)
    server.docker(nvidia=True)
    server.driver()
    result = await server.install()
    assert result.code == 0, result.out
    assert "missing" not in result.out
    assert "apt-get" not in result.calls
    assert "--gpus all" in result.calls


async def test_a_server_without_an_nvidia_card_gets_no_driver(
    make_stack: StackFactory, tmp_path: Path
) -> None:
    server = await _server(make_stack, tmp_path)
    result = await server.install("--setup")
    assert result.code == 0, result.out
    assert "no NVIDIA GPU found" in result.out
    assert "get.docker.com" in result.calls
    assert "apt-get" not in result.calls
    assert "--gpus" not in result.calls


async def test_an_old_working_driver_is_not_replaced(
    make_stack: StackFactory, tmp_path: Path
) -> None:
    server = await _server(make_stack, tmp_path)
    server.docker(nvidia=True)
    server.driver("535.309.01")
    result = await server.install("--setup")
    assert result.code == 0, result.out
    assert "driver here is 535" in result.out
    assert "apt-get" not in result.calls


async def test_an_installed_driver_that_does_not_answer_is_not_installed_again(
    make_stack: StackFactory, tmp_path: Path
) -> None:
    server = await _server(make_stack, tmp_path)
    server.docker(nvidia=True)
    server.card()
    server.stub("dpkg-query", "echo installed")
    result = await server.install("--setup")
    assert result.code == 0, result.out
    assert "Secure Boot" in result.out
    assert "apt-get" not in result.calls
    assert "--gpus" not in result.calls
