# Same recording with another ISRC — design (2026-12-02)

## Why
Labels publish one album several times (other UPC, other ISRCs). Example: Boy George
"Life" exists as TIDAL (UPC …428919), Apple (…428926) and Qobuz (…435535), each with its
own ISRCs, same titles and durations. Dedup only compared ISRCs, so abq downloaded every
edition and the library got "(2)" copies. Owner wants one copy per song: the best one.

## Rule (approved by the owner)
Two files are the same song when **either** the ISRC matches **or** the *song key*
matches, and in both cases channels match and durations differ by at most 2 s.

Song key = main artist + title, normalised:
- lower case, accents removed, punctuation folded to spaces;
- main artist = first name of the ARTIST tag (split on `,` `&` `;` `/` `feat.` …),
  ALBUMARTIST if ARTIST is missing;
- removed from the title: `feat.`/`ft.`/`con`/`with` credits, `(Explicit)`, `(Clean)`.
- everything else stays, so Remaster, Remix, Live, Acoustic, Radio Edit, Extended,
  Instrumental, Rerecorded… remain different songs. Owner (2026-12-02): a title marked
  as remaster is a remaster; the original is kept and the remaster goes apart.

## Where
- `orpheus/audio_evidence.py`: `song_key()`, `AudioEvidence.key`, `compatible()` uses it.
- `orpheus/isrc_library_index.py`: new column `skey` (+ index). `candidates(isrc, key)`
  returns files matching the ISRC or the key, each re-verified on disk.
- Delivery (`utils/stage_publish.py`) and direct mode (`orpheus/library_dedup.py`) pass
  the key, so a staged file of an already-owned song is dropped, or replaces the worse
  copy when `isrc_library_upgrade` is on. A log line says when the key (not the ISRC)
  matched.
- Existing rows get `skey` filled once on the NAS.

## Approaches considered
1. Exact normalised title (chosen): catches re-releases, never merges versions.
2. Title without any parentheses: catches more, but can merge remix/edit with original.

## Left out (later)
- Skipping at plan time (before download): the plan has no title/duration per service.
  Delivery already guarantees no duplicate lands; plan-time skip would only save time.
- Per-ISRC claim lock does not cover two different ISRCs of one song downloading at the
  same moment (rare; worst case one "(2)").
