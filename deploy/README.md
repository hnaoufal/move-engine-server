# Deploying on nc3

The service runs rootless under its own user, published on `127.0.0.1:8091` only. Caddy in front of
it terminates TLS for `chess.naoufal.de` and checks the bearer token; this service has no auth of
its own and must never be reachable from outside.

## First install

```sh
# as root
useradd --create-home --shell /usr/sbin/nologin move-engine
loginctl enable-linger move-engine

# as move-engine (machinectl shell move-engine@ or sudo -iu move-engine)
git clone https://github.com/hnaoufal/move-engine-server.git ~/move-engine-server
cd ~/move-engine-server
podman build -t move-engine -f deploy/Containerfile .
mkdir -p ~/.config/containers/systemd
cp deploy/move-engine.container ~/.config/containers/systemd/
systemctl --user daemon-reload
systemctl --user start move-engine
curl -s http://127.0.0.1:8091/engine/health   # {"ok":true,"stockfish":"Stockfish 19","maia3":"maia3-5m.fp32.onnx"}
```

The unit limits the container to 4 CPUs and 2 GB of memory (`PodmanArgs`), so Ollama, CI and the
other services on nc3 keep their share.

## Caddy

Inside the existing `chess.naoufal.de` site block, after the token check that already guards the
Ollama routes, add:

```caddy
handle /engine/* {
    reverse_proxy 127.0.0.1:8091
}
```

If Caddy runs in a container, `127.0.0.1` is the container itself: use the host's address as seen
from that container (for Podman `host.containers.internal`, with the port published on an address
the container can reach) instead. Reload Caddy afterwards.

Tokens live only in the Caddy configuration on the server, never in this repo.

## Update

```sh
cd ~/move-engine-server && git pull
podman build -t move-engine -f deploy/Containerfile .
systemctl --user restart move-engine
```

## Roll back

Every build keeps the previous image untagged: `podman images` shows it. Tag it back and restart:

```sh
podman tag <previous-image-id> move-engine:latest
systemctl --user restart move-engine
```

## nc3 as deployed (2026-11-29)

- User `move-engine`, repo in `~/move-engine-server`, unit in `~/.config/containers/systemd/`.
- Caddy runs in Docker (stack `/opt/n8n-ollama`), so the unit there publishes on the Docker
  bridge gateway instead of loopback: `PublishPort=172.18.0.1:8091:8080`. Caddy routes
  `handle /engine/* { reverse_proxy 172.18.0.1:8091 }`.
- Two tokens are accepted (owner and friends), read from `/opt/n8n-ollama/chess-tokens.env`
  (root only, `env_file` of the Caddy service). Revoke the friends token by replacing its value
  there and running `docker compose up -d caddy` in `/opt/n8n-ollama`.
- Manage the service: `sudo -u move-engine XDG_RUNTIME_DIR=/run/user/$(id -u move-engine)
  systemctl --user status move-engine` (run from a directory that user can read, e.g. `/tmp`).
