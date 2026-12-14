# Data attribution

`src/sire/data/helios-merged-timeline.json` is `examples/helios-merged-timeline.json`
from [ground-system-data-adapter](https://github.com/Robespierre17/ground-system-data-adapter)
commit `21fe9a205c26ae861f5b4f455a2b3f4900d2a088` (schema 1.1.0).

`src/sire/data/local_time_rows.json` is the one `Europe/Oslo` row in
`fixtures/synthetic/ksat/helios-week.csv` from that same commit
(`KS-20270118T014727-SVALSAT-2`).

The gsda package is a git dependency pinned to that commit, so the replay
reads the canonical models instead of a second copy of the schema. Both
projects are MIT licensed. The week is synthetic. It is not an AWS, KSAT, or
CCSDS product, and it is not for pointing or operations.
