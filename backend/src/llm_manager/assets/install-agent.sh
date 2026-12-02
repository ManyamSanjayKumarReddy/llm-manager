#!/usr/bin/env bash
# Installs the Wakeful agent on this GPU server. Run it as root:
#
#   curl -fsSL __WAKEFUL_URL__/install-agent.sh | sudo bash -s -- wkt_YOUR_TOKEN
#
# The agent runs as a Docker container that connects OUT to Wakeful: this server needs no open
# port, no certificate and no web-server rule. Running the command again updates the agent (the
# token is remembered); `--remove` takes it away again.
# If Docker, the NVIDIA driver or the NVIDIA Container Toolkit are missing, it lists them and asks
# before installing (`--setup` installs without asking).
set -euo pipefail

CONNECT_URL="__CONNECT_URL__"
IMAGE="${WAKEFUL_AGENT_IMAGE:-__AGENT_IMAGE__}"
# The vLLM image models run in (the build that aborts requests when a model is put to sleep). It is
# the only one the agent may start here, and it is downloaded once now so the first model starts fast.
VLLM_IMAGE="${WAKEFUL_VLLM_IMAGE:-__VLLM_IMAGE__}"
ALLOWED_IMAGES="${VLLM_IMAGE%:*},vllm-openai"
NAME="wakeful-agent"
CONF_DIR="/etc/wakeful-agent"
ENV_FILE="$CONF_DIR/agent.env"
WAIT_S=40
# What is installed on a server that lacks it.
MIN_DRIVER=570
DRIVER_PACKAGE="${WAKEFUL_DRIVER_PACKAGE:-nvidia-driver-580-server}"
DOCKER_SCRIPT_URL="https://get.docker.com"
TOOLKIT_URL="https://nvidia.github.io/libnvidia-container"
TOOLKIT_KEYRING="/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg"
TOOLKIT_LIST="/etc/apt/sources.list.d/nvidia-container-toolkit.list"
PCI_DEVICES="/sys/bus/pci/devices"
OS_RELEASE="/etc/os-release"

say() { printf '%s\n' "$*"; }
warn() { printf 'Warning: %s\n' "$*" >&2; }
die() { printf 'Error: %s\n' "$*" >&2; exit 1; }

usage() {
  cat <<USAGE
Wakeful agent installer

  install-agent.sh [wkt_TOKEN] [options]

  wkt_TOKEN            the connection token the Wakeful dashboard showed (not needed again when
                       updating: it is remembered in $ENV_FILE)
  --cache DIR[,DIR]    folders where model files live and containers may mount (default: the
                       ~/.cache of the sudo user and of root)
  --relay-ports P,P    ports of vLLM containers that Wakeful did not create but should reach
  --setup              install what is missing (Docker, the NVIDIA driver, the NVIDIA Container
                       Toolkit) without asking first
  --no-download        do not download the vLLM image now (it is downloaded when a model is created)
  --remove             stop and remove the agent and its saved settings
  -h, --help           this text
USAGE
}

token="" cache="" relay="" remove=0 prefetch=1 setup=0
while [ $# -gt 0 ]; do
  case "$1" in
    wkt_*) token="$1" ;;
    --cache) [ $# -ge 2 ] || die "--cache needs a folder"; cache="$2"; shift ;;
    --relay-ports) [ $# -ge 2 ] || die "--relay-ports needs a list of ports"; relay="$2"; shift ;;
    --setup) setup=1 ;;
    --no-download) prefetch=0 ;;
    --remove) remove=1 ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; die "unknown argument: $1" ;;
  esac
  shift
done

have() { command -v "$1" >/dev/null 2>&1; }

[ "$(id -u)" -eq 0 ] || die "run this as root: put 'sudo' before 'bash'"
if have docker; then
  docker info >/dev/null 2>&1 || die "Docker is installed but not running (try: systemctl start docker)"
fi

if [ "$remove" -eq 1 ]; then
  have docker || die "Docker is not installed on this server, so there is no agent to remove"
  docker rm -f "$NAME" >/dev/null 2>&1 || true
  rm -rf "$CONF_DIR"
  say "The Wakeful agent is removed. Your vLLM containers were not touched."
  say "Also delete this server's connection in the Wakeful dashboard (Servers > Connect agent > Disconnect)."
  exit 0
fi

saved() { [ -f "$ENV_FILE" ] && sed -n "s/^$1=//p" "$ENV_FILE" | head -n 1 || true; }

[ -n "$token" ] || token="$(saved AGENT_CONNECT_TOKEN)"
[ -n "$token" ] || { usage >&2; die "give the connection token from the Wakeful dashboard (Servers > Connect agent)"; }
grep -Eq '^wkt_[A-Za-z0-9_-]{32,}$' <<<"$token" || die "that does not look like a Wakeful token (it starts with wkt_)"

# Folders the agent may let containers mount: the model cache.
if [ -z "$cache" ]; then
  cache="$(saved AGENT_CACHE_ROOTS)"
fi
if [ -z "$cache" ]; then
  cache="/root/.cache"
  if [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != "root" ]; then
    home="$(getent passwd "$SUDO_USER" | cut -d: -f6 || true)"
    [ -n "$home" ] && [ -d "$home" ] && cache="$home/.cache,$cache"
  fi
fi
[ -n "$relay" ] || relay="$(saved AGENT_RELAY_PORTS)"
grep -Eq '^([0-9]+(,[0-9]+)*)?$' <<<"$relay" || die "--relay-ports: numbers separated by commas, for example 8025,8026"

# ---- what the server needs --------------------------------------------------------------------

# An NVIDIA graphics or compute card on the PCI bus (no lspci needed).
nvidia_card() {
  local device
  for device in "$PCI_DEVICES"/*; do
    [ "$(cat "$device/vendor" 2>/dev/null || true)" = "0x10de" ] || continue
    case "$(cat "$device/class" 2>/dev/null || true)" in 0x03*) return 0 ;; esac
  done
  return 1
}
driver_works() { have nvidia-smi && nvidia-smi -L >/dev/null 2>&1; }
# Installed, whether or not it is loaded: such a server needs a reboot or a repair, not a second driver.
driver_installed() {
  [ -e /proc/driver/nvidia/version ] && return 0
  have dpkg-query || return 1
  grep -qx installed <<<"$(dpkg-query -W -f='${db:Status-Status}\n' 'nvidia-driver-*' 2>/dev/null || true)"
}
docker_has_nvidia() {
  have docker && [[ "$(docker info --format '{{json .Runtimes}}' 2>/dev/null || true)" == *nvidia* ]]
}
ubuntu() { grep -qx 'ID=ubuntu' "$OS_RELEASE" 2>/dev/null; }

ask() {
  local answer=""
  { printf '%s [y/N] ' "$1" >/dev/tty && read -r answer </dev/tty; } 2>/dev/null || return 1
  [[ "$answer" == [yY] || "$answer" == [yY][eE][sS] ]]
}

# This script usually arrives on stdin (curl | bash), so nothing it runs may read stdin.
apt_get() { DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=300 "$@" </dev/null; }

install_docker() {
  local script
  say "Installing Docker ..."
  script="$(mktemp)"
  curl -fsSL "$DOCKER_SCRIPT_URL" -o "$script" || die "could not download $DOCKER_SCRIPT_URL (is this server online?)"
  sh "$script" </dev/null || die "installing Docker failed (see the lines above)"
  rm -f "$script"
  ! have systemctl || systemctl enable --now docker </dev/null >/dev/null 2>&1 || true
  docker info >/dev/null 2>&1 || die "Docker was installed but is not running (try: systemctl start docker)"
}

install_driver() {
  say "Installing the NVIDIA driver ($DRIVER_PACKAGE; this takes a few minutes) ..."
  apt_get update || die "apt-get update failed (see the lines above)"
  apt_get install -y "$DRIVER_PACKAGE" || die "installing $DRIVER_PACKAGE failed (see the lines above)"
}

install_toolkit() {
  say "Installing the NVIDIA Container Toolkit ..."
  apt_get update || die "apt-get update failed (see the lines above)"
  apt_get install -y ca-certificates curl gnupg || die "installing curl and gnupg failed"
  curl -fsSL "$TOOLKIT_URL/gpgkey" | gpg --batch --yes --dearmor -o "$TOOLKIT_KEYRING" \
    || die "could not get NVIDIA's signing key from $TOOLKIT_URL"
  curl -fsSL "$TOOLKIT_URL/stable/deb/nvidia-container-toolkit.list" \
    | sed "s#deb https://#deb [signed-by=$TOOLKIT_KEYRING] https://#g" >"$TOOLKIT_LIST" \
    || die "could not get NVIDIA's package list from $TOOLKIT_URL"
  apt_get update || die "apt-get update failed (see the lines above)"
  apt_get install -y nvidia-container-toolkit || die "installing the NVIDIA Container Toolkit failed"
  nvidia-ctk runtime configure --runtime=docker </dev/null || die "could not add the NVIDIA runtime to Docker"
  systemctl restart docker </dev/null || die "could not restart Docker (restart it, then run this again)"
}

need_docker=0 need_driver=0 need_toolkit=0
have docker || need_docker=1
if driver_works || nvidia_card; then
  if ! driver_works; then
    if driver_installed; then
      warn "an NVIDIA driver is installed but nvidia-smi does not work. Reboot if you have not since installing it; if you have, check that Secure Boot is not blocking it (mokutil --sb-state)."
    elif ubuntu && have apt-get; then
      need_driver=1
    else
      warn "this server needs the NVIDIA driver $MIN_DRIVER or newer. Install it yourself: it is only installed automatically on Ubuntu."
    fi
  fi
  if ! docker_has_nvidia; then
    if have apt-get; then
      need_toolkit=1
    else
      warn "install the NVIDIA Container Toolkit yourself: it is only installed automatically where apt-get is used."
    fi
  fi
else
  warn "no NVIDIA GPU found on this server: it can connect to Wakeful, but it cannot run models."
fi
if driver_works; then
  major="$(nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>/dev/null | head -n 1 | cut -d. -f1 || true)"
  if [[ "$major" =~ ^[0-9]+$ ]] && [ "$major" -lt "$MIN_DRIVER" ]; then
    warn "the NVIDIA driver here is $major; models need $MIN_DRIVER or newer. A working driver is not replaced automatically."
  fi
fi

if [ $((need_docker + need_driver + need_toolkit)) -gt 0 ]; then
  say "This server is missing:"
  [ "$need_docker" -eq 0 ] || say "  - Docker (installed with $DOCKER_SCRIPT_URL)"
  [ "$need_driver" -eq 0 ] || say "  - the NVIDIA driver ($DRIVER_PACKAGE); the server must be rebooted afterwards"
  [ "$need_toolkit" -eq 0 ] || say "  - the NVIDIA Container Toolkit (from NVIDIA's package repository)"
  if [ "$need_toolkit" -eq 1 ] && [ "$need_docker" -eq 0 ] && [ -n "$(docker ps -q 2>/dev/null || true)" ]; then
    say "Installing the toolkit restarts Docker: containers running now stop (those with a restart policy start again)."
  fi
  if [ "$setup" -eq 1 ] || ask "Install now?"; then
    umask 022 # apt must be able to read the key and package list added here
    [ "$need_docker" -eq 0 ] || install_docker
    [ "$need_driver" -eq 0 ] || install_driver
    [ "$need_toolkit" -eq 0 ] || install_toolkit
    if [ "$need_driver" -eq 1 ]; then
      ! have modprobe || modprobe nvidia </dev/null >/dev/null 2>&1 || true
      if ! driver_works; then
        say ""
        say "Not finished: reboot this server (sudo reboot), then run the same command again."
        exit 3
      fi
    fi
  elif [ "$need_docker" -eq 1 ]; then
    die "Docker is not installed on this server. Run the command again with --setup at the end to install what is missing, or install it yourself (https://docs.docker.com/engine/install/)."
  else
    warn "nothing was installed. Run the command again with --setup to install it."
  fi
fi

mounts=()
IFS=',' read -r -a folders <<<"$cache"
for folder in "${folders[@]}"; do
  case "$folder" in
    /*) ;;
    *) die "--cache: '$folder' is not an absolute path" ;;
  esac
  case "$folder" in
    *[[:space:]:]*) die "--cache: '$folder' must not contain spaces or colons" ;;
  esac
  mkdir -p "$folder"
  mounts+=(-v "$folder:$folder")
done

gpu=()
if docker_has_nvidia && driver_works; then
  gpu=(--gpus all)
else
  warn "Docker cannot use a GPU here (no working NVIDIA driver, or no NVIDIA runtime): the agent will not see any GPU, and Wakeful cannot create containers on this server."
fi

say "Pulling $IMAGE ..."
if ! docker pull "$IMAGE" >/dev/null 2>&1; then
  docker image inspect "$IMAGE" >/dev/null 2>&1 || die "could not download $IMAGE (is the name right, and is this server online?)"
  warn "could not download $IMAGE; using the copy already on this server."
fi

umask 077
mkdir -p "$CONF_DIR"
{
  printf 'AGENT_CONNECT_URL=%s\n' "$CONNECT_URL"
  printf 'AGENT_CONNECT_TOKEN=%s\n' "$token"
  printf 'AGENT_CACHE_ROOTS=%s\n' "$cache"
  printf 'AGENT_IMAGES=%s\n' "$ALLOWED_IMAGES"
  [ -z "$relay" ] || printf 'AGENT_RELAY_PORTS=%s\n' "$relay"
} >"$ENV_FILE"
chmod 600 "$ENV_FILE"

docker rm -f "$NAME" >/dev/null 2>&1 || true
# Host networking: the agent reaches the vLLM containers on 127.0.0.1, as Wakeful expects.
# The Docker socket is how it starts and stops containers (that is root-equivalent, so the agent
# only does what its code allows: labelled containers, allowlisted images, the cache folders).
docker run -d --name "$NAME" --restart unless-stopped --network host \
  --env-file "$ENV_FILE" \
  --security-opt no-new-privileges --cap-drop ALL \
  -v /var/run/docker.sock:/var/run/docker.sock \
  ${mounts[@]+"${mounts[@]}"} ${gpu[@]+"${gpu[@]}"} \
  "$IMAGE" >/dev/null

say "Waiting for the agent to reach Wakeful ..."
for _ in $(seq "$WAIT_S"); do
  logs="$(docker logs "$NAME" 2>&1 || true)"
  if grep -q "connected to Wakeful" <<<"$logs"; then
    say ""
    say "Connected: this server can now be managed from Wakeful ($CONNECT_URL)."
    if [ "$prefetch" -eq 1 ]; then
      say "Downloading the vLLM image $VLLM_IMAGE (several GB, only the first time) ..."
      if ! docker pull "$VLLM_IMAGE"; then
        warn "could not download $VLLM_IMAGE now; Wakeful will try again when you create a model."
      fi
    fi
    say ""
    say "Done. Go back to the dashboard: it shows 'Connected' and you can add models."
    say "Logs: docker logs -f $NAME      Update: run this command again      Remove: add --remove"
    exit 0
  fi
  if grep -q "refused the connection" <<<"$logs"; then
    docker logs --tail 5 "$NAME" >&2 || true
    docker rm -f "$NAME" >/dev/null 2>&1 || true
    die "Wakeful refused the token: copy it again from the dashboard, or create a new one (Servers > Connect agent > New token)."
  fi
  if [ "$(docker inspect -f '{{.State.Running}}' "$NAME" 2>/dev/null)" != "true" ] \
    || [ "$(docker inspect -f '{{.RestartCount}}' "$NAME" 2>/dev/null)" != "0" ]; then
    docker logs --tail 15 "$NAME" >&2 || true
    die "the agent keeps stopping right after it starts (see the lines above)."
  fi
  sleep 1
done
docker logs --tail 10 "$NAME" >&2 || true
die "the agent is running but could not reach $CONNECT_URL within ${WAIT_S}s (see the lines above). Is this server online, and is outbound HTTPS allowed?"
