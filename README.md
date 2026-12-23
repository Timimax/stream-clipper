# stream-clipper

A system that watches live streams, finds the moments worth posting, and turns them into captioned vertical videos. This repo holds the case study and three modules from it: both highlight detectors and the AI cost control.

![Detector staying quiet on normal chat and firing on a burst](results/zscore_simulation.png)

*Synthetic chat from `demo.py`, not real stream data.*

## How it works

```mermaid
flowchart LR
  A[Live stream] --> B[Chat detector]
  A --> C[Audio detector]
  B --> D[Capture from rolling recording]
  C --> D
  D --> E[Transcript, crop, captions]
  E --> F{Free checks}
  F -- fail --> X[Rejected]
  F -- pass --> G{AI judge, 1 to 10}
  G -- low --> X
  G -- high --> H[Content rules, duplicates, limits]
  H --> I[Scheduled post]
  G -. judge down .-> P[Parked for later]
```

## Results

From the full system's database, 28 July to 22 December 2026:

| Measure | Value |
| --- | --- |
| Candidate moments logged | 8,333 |
| Scored by the judge | 7,258 |
| Posted | 149 |
| AI requests, 12 August to 22 December | 12,169 |
| Estimated AI cost, from logged tokens | $36.27 |

Without prompt caching, the same tokens would have cost about $96.

## How good are its choices?

A first check on 100 clips, picked at random from the 1,131 scored clips still saved. An AI reviewer (a Claude model) labelled each one from still frames and the transcript, and the labels were fixed before the judge's scores were read.

| Judge's score | Strong | Usable | Nothing much happening | Total |
| --- | --- | --- | --- | --- |
| 6 or more | 5 | 5 | 1 | 11 |
| Below 6 | 8 | 35 | 46 | 89 |

When the judge says yes it is usually right: 10 of 11. But it gave 8 of the 13 strong clips less than 6, so it also throws good moments away. A bigger spike did not mean a better clip.

This is not a final accuracy figure. No person has labelled the clips yet, the reviewer and the judge are both Claude models, the reviewer had no sound or motion, and nearly all the clips come from one streamer.

## Decisions

**Median and MAD over mean and standard deviation.** The first detector raised its own bar when chat got busy, so it missed the best moments. Replaying three streams, detections rose from 4.3, 3.0 and 4.7 an hour to 7.5, 6.0 and 8.3. The chat around the extra detections was then read and matched real reactions.

**Audio as a second detector.** Some moments are loud but quiet in chat. The hard case is a recording that drops out and returns, which looks like a huge spike, so the detector compares against the room's normal level.

**Park clips when the judge is unavailable.** An API outage or a reached spending cap raises an error instead of returning a rejection, so good clips are not lost.

## Where it still fails

The target is at least two posts per stream. Across 16 streams measured between 18 November and 3 December, 3 met it. The judge's score is also only weakly linked to views (rank correlation 0.28 across 58 posted clips).

## Run it

Python 3.10 or newer. The modules use only the standard library, and the demo also needs `matplotlib`.

```bash
python -m unittest discover -s tests -v   # 15 tests
python demo.py                            # draws the chart above
```

## What is not here

The full pipeline is private because it holds account logins and other people's footage. These modules were adapted from it: comments are shorter, and the audio and cost modules were separated from the rest of the system.

I use Claude Code to write much of the code. I set the requirements and make the design decisions.
