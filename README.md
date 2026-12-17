# RJ DeepTutor

Before implementing an issue, follow the [mandatory verification guide](docs-for-dev/VERIFICATION.md) and [PR evidence checklist](.github/pull_request_template.md).

RJ DeepTutor is a standalone learning workspace for tutoring, document study, and knowledge bases. It is based on [DeepTutor](https://github.com/HKUDS/DeepTutor) and includes the LightRAG 1.5.7 source. See [source provenance](vendor/MANIFEST.md), the [Apache 2.0 license](LICENSE), and [third-party notices](THIRD_PARTY_NOTICES.md).

## Run locally with Docker

```sh
git clone https://github.com/Sarfia-786/rj-deeptutor.git
cd rj-deeptutor
docker compose -f compose.yaml config --quiet
HOST_PORT_FRONTEND=8080 docker compose -f compose.yaml up --build -d
```

Open `http://localhost:8080`. Omit `HOST_PORT_FRONTEND` to use 3782, or set it to a free port. The backend readiness endpoint is `http://localhost:8001/health/ready`. The app image is built from the checkout and installs LightRAG from `vendor/LightRAG`.

For the stack with the sandbox runner, run `python scripts/docker_compose.py up --build -d`. The helper defaults to `docker-compose.yml` and reads host ports from `data/user/settings/`. Use `-f` or `COMPOSE_FILE` to select another stack. To sign in to OpenAI Codex from a container, follow the [temporary OAuth bridge instructions](docs-for-dev/CONTAINERIZATION.md#temporary-local-codex-oauth-bridge).

## Run from source

Use Python 3.11–3.14 and Node.js 22 LTS. From the repository root:

```sh
python3 -m venv .venv
. .venv/bin/activate
scripts/install_vendored.sh
python -m pip install -r requirements/full.txt
python -m pip install -e . --no-deps
(cd web && npm ci --legacy-peer-deps)
deeptutor init --non-interactive
deeptutor start --dev
```

The install helper uses the Python interpreter currently on your PATH. Run it before installing the application. To install LightRAG by itself with pip, use `python -m pip install ./vendor/LightRAG` from the repository root. With uv, `uv sync --extra rag-lightrag` uses the repository's local source mapping. Run the full source requirements installation for the other app modules.

For separate development processes, start the API with `deeptutor serve --host 127.0.0.1 --port 8002` and the web app with `(cd web && BACKEND_PORT=8002 npm run dev -- --hostname 127.0.0.1 --port 3782)`. Use the same `DEEPTUTOR_HOME` for initialization and API startup when you set a custom runtime directory.

You can open the UI and check backend health without model credentials. Configure a chat model under Settings when you want to send messages. Configure an embedding model when you want to index documents.

## Offline license activation

Desktop and self-hosted installations can activate signed Pro and Team licenses through the billing API. See the [offline license setup and activation guide](docs-for-dev/OFFLINE_LICENSES.md).

## Optional network integrations

Provider auth (`openai-codex` OAuth login; `github-copilot` GitHub device login; `codebuddy` validates CodeBuddy SDK auth and starts login when needed) is available through `deeptutor provider login`.

Remote skill hubs and release lookups start disabled. Set `DEEPTUTOR_ENABLE_REMOTE_HUB=true` to use remote skill hubs. Override their API endpoints with `DEEPTUTOR_EDUHUB_URL` and `DEEPTUTOR_CLAWHUB_URL`. Set `DEEPTUTOR_CHECK_UPDATES=true` to check this repository's releases. KaTeX ships with the web app.

Publication and organization bot workflows require explicit repository variable opt-ins. See [development documentation](docs-for-dev/README.md) for the app architecture and module details.
