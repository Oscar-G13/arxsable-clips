# Arx Clips Status

- Date (Europe/Helsinki): 2027-01-01
- Application commit: `b21245b0c5866b8f33b66fa6f5ceaaa8e743942d`
- Upstream main: `73a557ea1411c85e99cbe85e8d3198da6ee1081f`
- Commits behind upstream: 894
- Last database backup: `db-2026-12-21.sql.gz` (12K)
- Last media backup: `media-2026-12-21.tar.gz` (151M)

## Container uptime

| Container | Started | Uptime | State | Health |
|---|---|---:|---|---|
| `supoclip-ai-worker` | 2026-12-31T06:02:16.707730846Z | 1d 01h 20m | running | healthy |
| `supoclip-backend` | 2026-12-31T06:02:16.481464979Z | 1d 01h 20m | running | healthy |
| `supoclip-frontend` | 2026-12-31T06:02:14.296853864Z | 1d 01h 20m | running | healthy |
| `supoclip-ollama` | 2026-12-31T06:02:16.568247196Z | 1d 01h 20m | running | healthy |
| `supoclip-postgres` | 2026-12-31T06:02:16.206979538Z | 1d 01h 20m | running | healthy |
| `supoclip-redis` | 2026-12-31T06:02:16.128757848Z | 1d 01h 20m | running | healthy |
| `supoclip-worker` | 2026-12-31T06:02:16.504234536Z | 1d 01h 20m | running | healthy |

## Docker Compose

```text
SERVICE     STATE     STATUS                  PORTS
ai-worker   running   Up 25 hours (healthy)   8000/tcp
backend     running   Up 25 hours (healthy)   127.0.0.1:8000->8000/tcp
frontend    running   Up 25 hours (healthy)   127.0.0.1:3107->3107/tcp
ollama      running   Up 25 hours (healthy)   11434/tcp
postgres    running   Up 25 hours (healthy)   5432/tcp
redis       running   Up 25 hours (healthy)   127.0.0.1:6379->6379/tcp
worker      running   Up 25 hours (healthy)   8000/tcp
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
