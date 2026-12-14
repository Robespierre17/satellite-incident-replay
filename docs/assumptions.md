# Assumptions

`sire assumptions` prints these sentences. They are also in the HTML footer. The orbit comes from the fictional TLE in gsda. The recorder numbers are a model sized so the X-band volumes in the fixture can be played back, not a telemetered fill.

Times are UTC. The timeline is gsda schema 1.1.0 from commit 21fe9a205c26ae861f5b4f455a2b3f4900d2a088. KSAT planned times are AOS/LOS. The CCSDS plan is beginning-of-track, 30-90 s earlier. An AWS reservation is inset by about 20 s after AOS and 15 s before LOS, unless that would invert the window.

A possible_duplicate is two providers, one site, and at least 80% of the shorter window in common. Reports that share a pass_group_id are one physical pass. Station records are not merged across networks.

Orbit: mean motion 15.05 rev/day from the fictional TLE, period 95.68 min, about 559 km above a 6371 km Earth. Ground-track speed used for distances is 6.97 km/s. HELIOS-2's mean anomaly is 8 deg ahead of HELIOS-1, about 2.13 min. Collect phase is measured from 00:00Z on the first day of the timeline. The absolute anomaly was chosen by gsda so that HELIOS-1 is over Svalbard during the maintenance window; collects are not tied to a real latitude.

Payload recorder: 384 GB decimal, dual-port. One 360 s collect per orbit is written at 400 Mbit/s. Initial fill is 45%. These three numbers are not telemetered. They are a round model that can supply the X-band volumes in the fixture without going empty or full. A completed or partial pass removes the reported bytes. A future pass removes 90% of information-rate capacity, the fraction the fixture uses for a success. S-band at 1.5 Mbit/s is TT&C and does not touch the recorder.

X-band playback is one-shot. A hole is missing unless another provider report of the same pass holds the bytes. ONE_SHOT_PLAYBACK selects which of those applies. Most Earth-observation missions retransmit. gsda's accounted loss stays full-rate capacity minus received bytes on each failed or partial report. Actually missing, when playback is one-shot, is only the shortfall below 90% of that capacity. The rest of the gap down from full rate is the same margin as a successful pass.

The X-band payload antenna is modeled as a steered beam, not isoflux. At about 559 km a narrow beam still covers tens of km on the ground, so two dishes at one site both see the carrier. Two sites thousands of km apart are not in one beam. An isoflux antenna would make same-spacecraft handovers non-events. The handover byte figure is an upper bound under the steered-beam model: those overlaps are short and one side is often near the mask, which is acquisition time rather than payload data.

Paid twice means two commercial networks on one pass that lasts at least 120 s and reaches at least 10 deg. The operator CCSDS plan matched to one portal booking is the same reservation, not a second invoice. Svalbard in this timeline has one network.

A product stays held while duplicate_status_disagreement is still in the file. Lateness is measured from LOS plus a 4 h SLA to the schedule export time. The file does not record an earlier release.

Moving a pass needs 3 min of setup and 2 min of teardown on the other dish. The handover number is the slower side of each open same-spacecraft X-band overlap. The recorder stress case drops the faster side, and the whole lower-elevation pass of an open antenna conflict.

No battery, thermal, or transmitter-current samples are invented. Link samples are only those in the gsda file. A carrier_locked flag is not turned into a lock transition. The Europe/Oslo row is transcribed from the KSAT fixture. A DST fault is an ambiguous or nonexistent wall time; this week is neither (Europe/Oslo springs forward on 28 Mar 2027).

The merged timeline and the Oslo row are vendored from [ground-system-data-adapter](https://github.com/Robespierre17/ground-system-data-adapter) at the commit above. See [ATTRIBUTION.md](../ATTRIBUTION.md).
