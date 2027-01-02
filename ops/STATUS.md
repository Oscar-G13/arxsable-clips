# Arx Clips Status

- Date (Europe/Helsinki): 2027-01-02
- Application commit: `dcb92c7de2cad9f68fa513c585e2c75ae3c0ab5d`
- Upstream main: `f1eda5c184473cb4097904a1b92398ecc1829fd2`
- Commits behind upstream: 895
- Last database backup: `db-2026-12-21.sql.gz` (12K)
- Last media backup: `media-2026-12-21.tar.gz` (151M)

## Container uptime

| Container | Started | Uptime | State | Health |
|---|---|---:|---|---|
| `supoclip-ai-worker` | 2026-12-31T06:02:16.707730846Z | 2d 01h 20m | running | healthy |
| `supoclip-backend` | 2026-12-31T06:02:16.481464979Z | 2d 01h 20m | running | healthy |
| `supoclip-frontend` | 2027-01-01T16:00:38.321367844Z | 0d 15h 22m | running | healthy |
| `supoclip-ollama` | 2026-12-31T06:02:16.568247196Z | 2d 01h 20m | running | healthy |
| `supoclip-postgres` | 2026-12-31T06:02:16.206979538Z | 2d 01h 20m | running | healthy |
| `supoclip-redis` | 2026-12-31T06:02:16.128757848Z | 2d 01h 20m | running | healthy |
| `supoclip-worker` | 2026-12-31T06:02:16.504234536Z | 2d 01h 20m | running | healthy |

## Docker Compose

```text
SERVICE     STATE     STATUS                  PORTS
ai-worker   running   Up 2 days (healthy)     8000/tcp
backend     running   Up 2 days (healthy)     127.0.0.1:8000->8000/tcp
frontend    running   Up 15 hours (healthy)   127.0.0.1:3107->3107/tcp
ollama      running   Up 2 days (healthy)     11434/tcp
postgres    running   Up 2 days (healthy)     5432/tcp
redis       running   Up 2 days (healthy)     127.0.0.1:6379->6379/tcp
worker      running   Up 2 days (healthy)     8000/tcp
```

## Database activity

| Metric | Total | Last 24 hours |
|---|---:|---:|
| Tasks | 1 | 0 |
| Clips | 3 | 0 |

## Disk use

- `/opt/supoclip`: 5.0G
- `supoclip_clips`: 4.0K
- `supoclip_ollama_data`: 12.8G
- `supoclip_postgres_data`: 64.9M
- `supoclip_redis_data`: 8.0K
- `supoclip_uploads`: 151.0M
- `supoclip_whisper_models`: 461.2M
