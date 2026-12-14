![Helios week replay](examples/replay.png)

Helios Imaging's bad week, 18-24 January 2027, replayed from the [gsda](https://github.com/Robespierre17/ground-system-data-adapter) timeline (schema 1.1.0). The page separates headline loss from bytes that are actually missing.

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

```text
8 Svalbard passes booked on two networks (paid twice)
3 Punta Arenas passes booked on two networks (paid twice)
1 committed pass collides with maintenance
25.33 GB of downlink lost to failed or partial passes
8 minutes of station conflict
```

3.21 GB of that 25.33 GB is missing (two HELIOS-2 frame-sync holes on Troll TR-4). 22.12 GB is an AWS report of a pass KSAT received, 21.18 GB. The maintenance overlap is 84 s on the plan and 22 s after physical AOS; the S-band contact still completed. The 8 minutes is still open on 24 Jan: both spacecraft are on Troll TR-3, and TR-4 is free (11.29 GB at risk if HELIOS-1 is dropped). Six of the eleven double bookings can still be cancelled. Eighteen later X-band handovers would give up 18.24 GB on the slower side. That is not in the 25.33 GB.

Assumptions: [docs/assumptions.md](docs/assumptions.md). Synthetic data, not for operations.
