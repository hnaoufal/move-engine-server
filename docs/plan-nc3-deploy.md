# nc3 Deployment Plan (part 2 of TestFlight for friends, lt-4yi8hb)

Approved by Hicham on 2026-11-29 ("Yes, all of it"). Spec: `hnaoufal/move-companion` →
`docs/superpowers/specs/2026-11-29-testflight-for-friends-design.md`, section 3.

- [x] Look at nc3 read-only: Caddy runs in the Docker compose stack `/opt/n8n-ollama` (network
      `n8n-ollama_default`, gateway `172.18.0.1`); the Caddyfile and 4 backups held the plaintext
      token world-readable.
- [x] Create user `move-engine` (no login shell, lingering), clone this repo, `podman build`.
- [x] Install the Quadlet unit with `PublishPort=172.18.0.1:8091:8080` (Caddy's container reaches
      the host there; the address is not routed from the internet). Check: health from the host and
      from inside the Caddy container; limits `cpus=4`, `mem=2 GiB`.
- [x] Tokens: new owner + friends token in `/opt/n8n-ollama/chess-tokens.env` (mode 600), passed to
      Caddy with `env_file`; the Caddyfile references `{$CHESS_TOKEN_OWNER}` / `{$CHESS_TOKEN_FRIENDS}`
      and holds no secret; old backups set to mode 600. Backups taken first
      (`Caddyfile.bak.1795982228`, `docker-compose.yml.pre-chess-tokens.1795982228`).
- [x] Validate (`caddy validate`, `caddy adapt` shows one header matcher with both values = OR),
      recreate the Caddy container.
- [x] Verify through `https://chess.naoufal.de`: no/bad token → 401; owner and friends token →
      `/engine/health` ok and `/api/tags` 200; the old token → 401; other sites still answer.
- [x] Tokens copied to Hicham's Mac (`~/.config/move-companion/owner-token`, `friends-token`, mode 600).
- [x] Document in `deploy/README.md` and the Obsidian vault.
