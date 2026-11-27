# KHOME Classroom

Self-hosted school desk + Pixel Watch stack: site allow-lists, parent approvals,
MeshCentral remote view, and **Classroom Watch** (Wear OS Gecko browser).

**License:** [GPL-3.0](LICENSE) for this project’s code. Bundled **GeckoView** is
[MPL-2.0](NOTICE) (Mozilla).

## Layout

| Path | Role |
|------|------|
| `server/` | Docker classroom gate (url-gate), Windows scripts, HA snippets |
| `wearos/` | Classroom Watch Android / Wear OS app |

## Classroom Watch (Play / public)

The published app does **not** embed your home server. On first launch the watch
asks for:

1. Gate **hostname** (e.g. `classroom.example.com`)
2. **Watch token** from your server (`watch_token`)
3. Optional device name (default `Classroom-Watch`)

Private sideload builds can still bake host/token via `wearos/local.properties`
(see `wearos/build-apk.sh`).

## Server quick start

See `server/README.md`. Typical deploy on a LAN host with Docker + Caddy/DuckDNS.

## Building the watch APK

```bash
cd wearos
bash build-apk.sh   # docker-svr style; needs Android build image
```

## Contributing / source for GeckoView

GeckoView source matching the version in `wearos/app/build.gradle.kts` is
available from Mozilla’s mercurial trees (see NOTICE).
