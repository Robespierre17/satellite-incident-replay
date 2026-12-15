![Helios week replay](examples/replay.png)

Live demo: https://robespierre17.github.io/satellite-incident-replay/

Helios Imaging, 18-24 Jan 2027, replayed from the [gsda](https://github.com/Robespierre17/ground-system-data-adapter) timeline. The accounted headline stays gsda's. The page leads with what is actually missing.

## Run it

Python 3.11+.

```bash
uv sync --group dev
uv run sire summary
uv run sire replay --html /tmp/helios-replay.html
uv run pytest
```

The checked-in page is [examples/helios-replay.html](examples/helios-replay.html).

## What the week shows

Headline: 25.33 GB lost. Actually missing: 1.06 GB (2 frame-sync holes on Troll TR-4). The rest is one pass reported twice.

Paid twice: 2 commercial passes at Punta Arenas. 8 Svalbard rows are the operator plan matched to the same KSAT booking, not a second invoice. Handover upper bound: 18.24 GB.

```text
8 Svalbard passes booked on two networks (paid twice)
3 Punta Arenas passes booked on two networks (paid twice)
1 committed pass collides with maintenance
25.33 GB of downlink lost to failed or partial passes
8 minutes of station conflict
```

That block is gsda's summary, unchanged. Assumptions: [docs/assumptions.md](docs/assumptions.md). Synthetic, not for operations.
