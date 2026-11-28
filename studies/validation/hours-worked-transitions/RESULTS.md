# Hours-worked readings across the correction

Selective repair and full reconstruction of the native reader agreed before correction on all 85 quarter-seed pairs and again on all 85 afterward. We scored each read against the BLS value for its own edition at one decimal place. All 48 pairs that were wrong afterward had already been wrong. A read can miss the publisher's value in both editions even as its numerical output changes. [Field records](pairs.csv) and [counts for all eight methods](summary.json).

| Reader and repair | Correct in both editions | Became wrong | Became correct | Wrong in both editions |
|---|---:|---:|---:|---:|
| Native reader, selective repair | 35 | 0 | 2 | 48 |
| Native reader, full reconstruction | 35 | 0 | 2 | 48 |
| History-free reader, selective repair | 85 | 0 | 0 | 0 |
| History-free reader, full reconstruction | 85 | 0 | 0 | 0 |
| Versioned SQLite | 85 | 0 | 0 | 0 |
| Canonical minimum norm | 85 | 0 | 0 | 0 |
| Matched-cue minimum norm | 85 | 0 | 0 | 0 |
| Original global full | 2 | 0 | 1 | 82 |

The 48 persistent native errors span 15 of 17 changed quarters. The two native reads that became correct were both for 2019 Q1, at seeds 23 and 71. For 2020 Q2 at seed 11, the shared revised output was approximately -43.5377 percent and displayed as -43.5 percent. BLS had revised -45.9 to -44.0 percent. All five seeds missed the revised 2020 Q2 value.

The archived score records reconstruct 680 pairs of before and after readings across eight methods. We checked all 680 reconstructed before readings and saved after readings against the two corresponding observations in the original worker outputs. These repeated observations describe 17 revised quarters in one BLS notice. [Reproduction instructions](README.md)
