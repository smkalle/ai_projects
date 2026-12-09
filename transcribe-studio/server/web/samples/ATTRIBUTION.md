# Bundled test samples

These clips exist so the upload form can be exercised without hunting for an
audio file. They are deliberately small: the whole directory is under 1 MB.

**Dataset:** [The LJ Speech Dataset](https://www.kaggle.com/datasets/mathurinache/the-lj-speech-dataset)
on Kaggle (upstream: <https://keithito.com/LJ-Speech-Dataset/>)
**License:** CC0 1.0 — public domain dedication, so redistribution is allowed
**Read by:** Linda Johnson
**Text:** *A History of the Art of Printing* (public domain)

| File | Built from | Length |
| --- | --- | --- |
| `tiny.mp3` | `LJ001-0002.wav` | 1.9 s |
| `short.mp3` | `LJ001-0005.wav` | 8.1 s |
| `long.mp3` | `LJ001-0001`, `-0003`, `-0004`, `-0005`, `-0007`, `-0010`, `-0012` joined with 0.4 s of silence | 60.5 s |

Processing: the dataset ships 22.05 kHz mono 16-bit WAV; these were downsampled
to 16 kHz mono and encoded as MP3 at 64 kbps — the same shape the extension
uploads, and small enough to keep the repository light.

`index.json` carries the reference transcripts. The Kaggle copy normalises
numbers to words ("1455" → "fourteen fifty-five"), which is what the speaker
says and what an ASR model is expected to produce. Clips were joined mid
paragraph, so sentence breaks were inserted by hand: compare word sequences,
not punctuation.

Regenerate with ffmpeg if you ever want different clips — nothing here is
generated at runtime.
