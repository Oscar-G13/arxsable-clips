# Arx Clips Status

- Date (Europe/Helsinki): 2026-12-24
- Application commit: `ca733319f89273410565d44126c2ad008ee6d1b2`
- Upstream main: `6571ab850469c7a287bb1c95fc3253e3e09b844f`
- Commits behind upstream: 680
- Last database backup: `db-2026-12-21.sql.gz` (12K)
- Last media backup: `media-2026-12-21.tar.gz` (151M)

## Container uptime

| Container | Started | Uptime | State | Health |
|---|---|---:|---|---|
| `supoclip-ai-worker` | 2026-12-21T17:48:59.456132688Z | 2d 13h 34m | running | healthy |
| `supoclip-backend` | 2026-12-21T17:48:59.660774735Z | 2d 13h 34m | running | healthy |
| `supoclip-frontend` | 2026-12-21T20:07:50.732744074Z | 2d 11h 15m | running | healthy |
| `supoclip-ollama` | 2026-12-21T14:38:54.841709007Z | 2d 16h 44m | running | healthy |
| `supoclip-postgres` | 2026-12-21T14:38:54.63819226Z | 2d 16h 44m | running | healthy |
| `supoclip-redis` | 2026-12-21T14:38:56.441862906Z | 2d 16h 44m | running | healthy |
| `supoclip-worker` | 2026-12-21T17:49:10.469022875Z | 2d 13h 33m | running | healthy |

## Docker Compose

```text
SERVICE     STATE     STATUS                PORTS
ai-worker   running   Up 2 days (healthy)   8000/tcp
backend     running   Up 2 days (healthy)   127.0.0.1:8000->8000/tcp
frontend    running   Up 2 days (healthy)   127.0.0.1:3107->3107/tcp
ollama      running   Up 2 days (healthy)   11434/tcp
postgres    running   Up 2 days (healthy)   5432/tcp
redis       running   Up 2 days (healthy)   127.0.0.1:6379->6379/tcp
worker      running   Up 2 days (healthy)   8000/tcp
```

## Database activity

| Metric | Total | Last 24 hours |
|---|---:|---:|
| Tasks | 1 | 0 |
| Clips | 3 | 0 |

## Disk use

- `/opt/supoclip`: 4.0G
- `supoclip_clips`: 4.0K
- `supoclip_ollama_data`: 12.8G
- `supoclip_postgres_data`: 64.9M
- `supoclip_redis_data`: 8.0K
- `supoclip_uploads`: 151.0M
- `supoclip_whisper_models`: 461.2M
