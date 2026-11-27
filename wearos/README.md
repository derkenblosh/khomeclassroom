# Classroom Watch (Wear OS)

Standalone Pixel Watch reporter + gated Gecko browser for a self-hosted
[KHOME Classroom](../README.md) gate.

## First launch (Play / public builds)

Enter your classroom **hostname** and **watch token**. Nothing is hard-coded to a
particular DuckDNS name.

## Private sideload

```bash
# local.properties (not committed)
watch.host=your.classroom.host
watch.token=...
bash build-apk.sh
bash sideload.sh WATCH_IP:CONNECT_PORT
```

## License

Project code: GPL-3.0 (see repo root). GeckoView: MPL-2.0 (see NOTICE).
