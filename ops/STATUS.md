# Arx Clips Status

- Date (Europe/Helsinki): 2026-12-28
- Application commit: `839857821fa7ab2969e08f1b598bd7be8d840803`
- Upstream main: `0654a8a27f9a8479c018481baf4ae447fab25608`
- Commits behind upstream: 727
- Last database backup: `db-2026-12-21.sql.gz` (12K)
- Last media backup: `media-2026-12-21.tar.gz` (151M)

## Container uptime

| Container | Started | Uptime | State | Health |
|---|---|---:|---|---|
| `supoclip-ai-worker` | 2026-12-21T17:48:59.456132688Z | 6d 13h 34m | running | healthy |
| `supoclip-backend` | 2026-12-21T17:48:59.660774735Z | 6d 13h 34m | running | healthy |
| `supoclip-frontend` | 2026-12-21T20:07:50.732744074Z | 6d 11h 15m | running | healthy |
| `supoclip-ollama` | 2026-12-21T14:38:54.841709007Z | 6d 16h 44m | running | healthy |
| `supoclip-postgres` | 2026-12-21T14:38:54.63819226Z | 6d 16h 44m | running | healthy |
| `supoclip-redis` | 2026-12-21T14:38:56.441862906Z | 6d 16h 44m | running | healthy |
| `supoclip-worker` | 2026-12-21T17:49:10.469022875Z | 6d 13h 33m | running | healthy |

## Docker Compose

```text
SERVICE     STATE     STATUS                PORTS
ai-worker   running   Up 6 days (healthy)   8000/tcp
backend     running   Up 6 days (healthy)   127.0.0.1:8000->8000/tcp
frontend    running   Up 6 days (healthy)   127.0.0.1:3107->3107/tcp
ollama      running   Up 6 days (healthy)   11434/tcp
postgres    running   Up 6 days (healthy)   5432/tcp
redis       running   Up 6 days (healthy)   127.0.0.1:6379->6379/tcp
worker      running   Up 6 days (healthy)   8000/tcp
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
