<p align="center">
  <img src="frontend/public/arx-clips-logo.png" alt="Arx Clips" width="280" />
</p>

<h1 align="center">Arx Clips</h1>

<p align="center">
  Private, self-hosted AI video clipping for turning long recordings into editable vertical clips.
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0-blue.svg" alt="License: AGPL-3.0" /></a>
  <a href="https://clips.arxsable.ai"><img src="https://img.shields.io/badge/app-clips.arxsable.ai-black.svg" alt="Arx Clips application" /></a>
  <a href="docs/README.md"><img src="https://img.shields.io/badge/docs-docs%2F-green.svg" alt="Documentation" /></a>
  <a href="https://discord.gg/Sz9ZD5REXg"><img src="https://img.shields.io/badge/Discord-Join%20the%20community-5865F2?logo=discord&amp;logoColor=white" alt="Join the Arx Clips Discord community" /></a>
</p>

Arx Clips accepts uploaded video, transcribes it, proposes promising moments, scores candidates, creates face-aware vertical crops, adds word-synced captions, and exports platform-ready clips. The production deployment is private and requires an authorized account.

## Production

- Application: [clips.arxsable.ai](https://clips.arxsable.ai)
- API: `clips-api.arxsable.ai`
- Deployment: Docker Compose project `supoclip` under `/opt/supoclip` on the shared Helsinki host
- Operations: use `ops/deploy.sh`; do not run `docker compose down -v`

The internal deployment identifiers retain their historical names for compatibility with persisted volumes, database credentials, queues, API headers, and systemd units. They are not the customer-facing product name.

## Features

- AI-assisted clip discovery and scoring
- Face-aware 9:16 reframing
- Word-synced captions and editable templates
- Built-in clip editor and social export presets
- Configurable transcription and language-model providers
- Private file uploads with durable media storage
- REST API and optional MCP integration

File uploads are operational. YouTube link imports currently remain unavailable because YouTube challenges the server-side downloader; the application reports that state directly instead of presenting link import as healthy.

## Development

You need Docker, an [AssemblyAI](https://www.assemblyai.com/) API key for transcription, and one LLM provider key (Google, OpenAI, Anthropic, or a local Ollama).

```bash
git clone https://github.com/Oscar-G13/arxsable-clips.git
cd supoclip
```

Create a `.env` in the root with your keys:

```env
ASSEMBLY_AI_API_KEY=your_assemblyai_api_key
LLM=google-gla:gemini-3-flash-preview
GOOGLE_API_KEY=your_google_api_key
```

Then start everything:

```bash
docker-compose up -d
```

First startup takes a few minutes; watch it with `docker-compose logs -f`. Once healthy, open [http://localhost:3107](http://localhost:3107), create an account, and start clipping. The backend API lives at [http://localhost:8000](http://localhost:8000) with interactive docs at `/docs`.

The template sets `FRONTEND_PORT=3107`. Existing deployments without this setting keep port `3001`; preserve that port if your production reverse proxy uses it. See the [setup guide](docs/setup.md) for custom ports and public URLs.

To run fully local with Whisper and Ollama (including the Docker networking Ollama needs), see the [self-hosting tutorial](https://clips.arxsable.ai/blog/self-host-arx-clips-docker#local). To use a different LLM provider or configure the optional pieces (B-roll, analytics, emails, YouTube metadata), see the [configuration guide](docs/configuration.md). If something misbehaves, the [troubleshooting guide](docs/troubleshooting.md) covers the common failure modes.

## Documentation

Everything beyond this page lives in [`docs/`](docs/README.md):

| Guide | What it covers |
|---|---|
| [Setup](docs/setup.md) | Docker-first install, local development, first-run checklist |
| [Configuration](docs/configuration.md) | Every environment variable, operating modes, provider options |
| [App Guide](docs/app-guide.md) | Screens, workflows, admin features, hosted vs self-host |
| [Architecture](docs/architecture.md) | How the frontend, API, worker, queue, and pipeline fit together |
| [API Reference](docs/api-reference.md) | Backend endpoints, API keys, admin and billing routes |
| [Development](docs/development.md) | Running locally without Docker, testing, contributing workflow |
| [Troubleshooting](docs/troubleshooting.md) | Fixes for the common ways things go wrong |

## Community

Join the [Arx Clips Discord](https://discord.gg/Sz9ZD5REXg) to share your clips, swap editing tips, ask for help with self-hosting, or suggest a feature.

## Development & Testing

The stack runs locally without Docker too — see [development](docs/development.md) for the backend (`uv` + FastAPI + ARQ worker) and frontend (Next.js + pnpm) commands. The test suite spans pytest, Vitest, and Playwright, all reachable from the repo root:

```bash
make test
```

## License

Arx Clips is distributed under the [AGPL-3.0 License](LICENSE). Copyright and contribution history remain preserved in the repository history.
