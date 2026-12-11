# MySpeedPuzzling AI

Models trained on [MySpeedPuzzling](https://myspeedpuzzling.com)'s own data, and the services around them:

- **Nightly jobs** that learn what players will enjoy (not only how fast they'll be), find swaps already sitting
  in the data, rank notifications, sort moderation queues - and push their results back to MySpeedPuzzling.
- **The query encoder**: turns a typed search ("cats in a library at night") into a vector, for search that
  understands pictures.

It is the companion of the [MySpeedPuzzling application](https://github.com/myspeedpuzzling/myspeedpuzzling.com).
The two talk only through MySpeedPuzzling's internal API; this repository never touches its database, and
MySpeedPuzzling never waits on it. See [docs/architecture.md](docs/architecture.md).

## What is not here

This repository is public. **No player data, exports, evaluation sets built from real rows, or trained weights are
ever committed** - they live on private storage. What you find here is code, synthetic test fixtures, and the
journal of what we measured.

## Run it

```sh
uv sync
uv run pytest
uv run msp-ai check
```

## Docs

- [Architecture](docs/architecture.md) - how data flows between MySpeedPuzzling and this repository
- [Decisions](docs/decisions.md) - what we decided and why
- [Roadmap](docs/roadmap.md) - what gets built in which order
- [Journal](docs/journal.md) - what ran and what we measured

## Licence

MIT
