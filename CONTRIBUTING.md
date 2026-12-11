# Contributing to FPL Scout

FPL Scout is a Fantasy Premier League scout dashboard built on the official FPL API. Contributions are welcome — keep them small and focused.

## Setup

```bash
pip install -r requirements.txt
python run.py refresh   # fetch players, teams, gameweeks, fixtures
```

## Tests

Run these before opening a pull request:

```bash
python3 -m unittest discover -s tests   # Python rules (scout, transfers, captain, fixtures, config, store)
node tests/test_decisions.js            # My week decision rules and storage
node tests/test_xi.js                   # Starting XI & bench picker
node tests/test_foreign.js              # Load-your-team: proxy fetch, foreign team build, decision scoping
```

## How to contribute

1. Fork the repo and work on a branch.
2. Keep the change small — one thing per pull request.
3. Describe what changed and why in the pull request.
4. Do not change the snapshot squad in `config/team.yaml` unless the team actually changed — the live squad comes from the entry ID when one is set.

## Data rules

- All prices, points, fixtures and ownership come from the official FPL API or the verified snapshot. Nothing is invented.
- No scraping, no paid services, no API keys.
- The dashboard is published from `docs/` via GitHub Pages; `python run.py export` writes `docs/data.json`.
