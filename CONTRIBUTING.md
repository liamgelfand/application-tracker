# Contributing

Thanks for your interest in improving Job Application Tracker! Contributions of all kinds are welcome: bug reports, feature ideas, docs, and code.

## Getting set up

See the [README](README.md) for full setup. In short:

```bash
make setup   # install backend + frontend dependencies
make dev     # run both servers
```

- Backend: Python + FastAPI in `backend/`
- Frontend: React + TypeScript (Vite) in `frontend/`

## Development workflow

1. Fork the repo and create a branch: `git checkout -b feat/my-change`.
2. Make your change. Keep the scope focused.
3. Make sure it builds and imports cleanly (this is what CI checks):
   - Backend: `cd backend && ruff check . && pytest --cov=app`
   - Frontend: `cd frontend && npx tsc --noEmit && npm run test && npm run build`
4. Commit with a clear message (see below) and open a pull request.

## Database migrations

The schema is managed with [Alembic](https://alembic.sqlalchemy.org/). The app
upgrades the database to the latest revision on every startup (and after a
backup restore), so users never run migrations by hand.

When you change `backend/app/models.py`, add a revision in the same PR:

```bash
cd backend
alembic revision --autogenerate -m "add foo to applications"
```

Review the generated file in `backend/alembic/versions/` before committing —
autogenerate misses some changes (renames, server defaults) and SQLite needs
batch mode for most alterations, which `env.py` enables. Check it applies with
`alembic upgrade head`. New non-nullable columns need a `server_default`, since
existing rows have no value.

`tests/test_migrations.py` fails if the models and the migrations disagree,
so CI catches a forgotten revision. The CLI uses the same database as the app
(`DATA_DIR` or the per-user data directory); point `DATA_DIR` at a scratch
directory if you don't want to touch your real data.

## Commit messages

We loosely follow [Conventional Commits](https://www.conventionalcommits.org/):

- `feat: ...` a new feature
- `fix: ...` a bug fix
- `docs: ...` documentation only
- `refactor: ...`, `chore: ...`, `test: ...`

## Guidelines

- Never commit secrets. API keys and email passwords live in the local SQLite DB (`data/`), which is gitignored. Double-check `git status` before committing.
- Keep the app runnable with zero paid services (SQLite + optional local Ollama).
- Prefer small, reviewable PRs.

## Reporting bugs / requesting features

Please use the issue templates. Include steps to reproduce for bugs, and the "why" for feature requests.
