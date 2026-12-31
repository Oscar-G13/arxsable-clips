# Arx Clips Status

- Date (Europe/Helsinki): 2026-12-31
- Application commit: `53125bb5ce154899e40c84bf15e02012cedefb5c`
- Upstream main: `49af82b786862a993491d0115f844cc9fecef986`
- Commits behind upstream: 892
- Last database backup: `db-2026-12-21.sql.gz` (12K)
- Last media backup: `media-2026-12-21.tar.gz` (151M)

## Container uptime

| Container | Started | Uptime | State | Health |
|---|---|---:|---|---|
| `supoclip-ai-worker` | 2026-12-31T06:02:16.707730846Z | 0d 01h 20m | running | healthy |
| `supoclip-backend` | 2026-12-31T06:02:16.481464979Z | 0d 01h 20m | running | healthy |
| `supoclip-frontend` | 2026-12-31T06:02:14.296853864Z | 0d 01h 20m | running | healthy |
| `supoclip-ollama` | 2026-12-31T06:02:16.568247196Z | 0d 01h 20m | running | healthy |
| `supoclip-postgres` | 2026-12-31T06:02:16.206979538Z | 0d 01h 20m | running | healthy |
| `supoclip-redis` | 2026-12-31T06:02:16.128757848Z | 0d 01h 20m | running | healthy |
| `supoclip-worker` | 2026-12-31T06:02:16.504234536Z | 0d 01h 20m | running | healthy |

## Docker Compose

```text
SERVICE     STATE     STATUS                       PORTS
ai-worker   running   Up About an hour (healthy)   8000/tcp
backend     running   Up About an hour (healthy)   127.0.0.1:8000->8000/tcp
frontend    running   Up About an hour (healthy)   127.0.0.1:3107->3107/tcp
ollama      running   Up About an hour (healthy)   11434/tcp
postgres    running   Up About an hour (healthy)   5432/tcp
redis       running   Up About an hour (healthy)   127.0.0.1:6379->6379/tcp
worker      running   Up About an hour (healthy)   8000/tcp
```

## Database activity

| Metric | Total | Last 24 hours |
|---|---:|---:|
| Tasks | 1 | 0 |
| Clips | 3 | 0 |

## Disk use

- `/opt/supoclip`: 4.1G
- `supoclip_clips`: 4.0K
- `supoclip_ollama_data`: 12.8G
- `supoclip_postgres_data`: 64.9M
- `supoclip_redis_data`: 8.0K
- `supoclip_uploads`: 151.0M
- `supoclip_whisper_models`: 461.2M
