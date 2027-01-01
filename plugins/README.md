# Roh4nAPI plugins

Each top-level Python file exposing a FastAPI `router` is automatically loaded
by `core/plugin_manager.py` at startup. Add a new plugin as `plugins/name.py`.

## Proxy plugin

The proxy plugin reads snapshots in `plugins/data/` and exposes:

- `GET /proxy/` — plugin information
- `GET /proxy/stats` — counts by proxy type
- `GET /proxy/list/{http|socks4|socks5}?page=1&limit=100` — paginated list
- `GET /proxy/random/{http|socks4|socks5}` — one random entry
- `GET /proxy/check/{http|socks4|socks5}/{ip:port}` — checks one exact bundled entry

The supplied source archive contains only `http.txt`, `socks4.txt`, and
`socks5.txt` address lists. It has no country metadata, so country filtering
is not implemented. The checker requires `httpx[socks]` and makes an outbound
request to `https://api.ipify.org`; SOCKS support is optional at runtime.

Public proxies are untrusted. Do not send passwords, tokens, private data, or
sensitive traffic through them. The list is a snapshot and is not guaranteed
live; a successful check is only a point-in-time result.


## Plugin-specific outbound proxy failover

Plugins may import `request_with_failover` from `core.proxy_rotation` and pass
their own stable plugin name. Each plugin reads its own `<PLUGIN>_PROXY_*`
environment variables, so enabling a pool for one plugin does not affect any
other plugin. Configure proxy URLs that you own or are explicitly authorized
to use. The helper retries only transport/connectivity failures. It does not
rotate on HTTP responses such as 403 or 429; those responses must be respected.

Example: set `YOUTUBE_PROXY_ENABLED=true` and provide a comma-separated list
in `YOUTUBE_PROXY_URLS`. Keep credentials in deployment environment secrets,
not in source control.


## Integrated APIs

- `GET /roh4n-yt/health`, `/roh4n-yt/web`, `/roh4n-yt/stats`
- `GET /roh4n-yt/download?url=<YouTube URL>&type=audio|video`
- `GET /roh4n-yt/stream/{video_id}?type=audio|video&token=<download token>`
- `GET /songs/api/search?q=<query>&limit=10`
- `GET /songs/api/song/{video_id}`
- `GET /songs/api/random?limit=10`
- `GET /songs/api/songs?page=1&limit=50`
- `GET /songs/api/stats`
- `GET /waifus/Random`, `/waifus/Find?name=...`, `/waifus/List`, `/waifus/Stats`, `/waifus/Ping`
- Waifus writes: `/waifus/Waifuadd`, `/waifus/Update`, `/waifus/Rmwafus`, `/waifus/RmById/{waifu_id}`

Each API is mounted as an isolated FastAPI sub-application. See the root `/docs`
for the Roh4nAPI core and each mounted API's `/docs` or `/swagger` page.
