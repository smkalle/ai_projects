# Bundled test samples

These clips exist so the upload form can be exercised without hunting for an
audio file. They are deliberately small: the whole directory is under 1 MB.

Both sources are **CC0 1.0** (public-domain dedication), so redistribution is
allowed; both were downloaded from Kaggle.

## English — The LJ Speech Dataset

Kaggle: <https://www.kaggle.com/datasets/mathurinache/the-lj-speech-dataset>
Upstream: <https://keithito.com/LJ-Speech-Dataset/>
Read by: Linda Johnson · Text: *A History of the Art of Printing* (public domain)

| File | Built from | Length |
| --- | --- | --- |
| `tiny.mp3` | `LJ001-0002.wav` | 1.9 s |
| `short.mp3` | `LJ001-0005.wav` | 8.1 s |
| `long.mp3` | `LJ001-0001`, `-0003`, `-0004`, `-0005`, `-0007`, `-0010`, `-0012` joined with 0.4 s of silence | 60.5 s |

## Japanese — CSS10 single speaker (Natsume Sōseki, *Meian*)

Kaggle: <https://www.kaggle.com/datasets/bryanpark/japanese-single-speaker-speech-dataset>
Upstream: <https://github.com/kyubyong/css10>
Read by: a LibriVox volunteer · Text: *Meian* by Natsume Sōseki (public domain)

| File | Built from | Length |
| --- | --- | --- |
| `ja-short.mp3` | `meian_0002.wav` | 9.1 s |
| `ja-long.mp3` | `meian_0004`, `-0005`, `-0006`, `-0007`, `-0008`, `-0009` joined with 0.4 s of silence | 49.2 s |

The Kaggle copy of CSS10 puts the transcripts in `transcript.txt`, one line per
clip: `path|original script|normalised (romaji)|duration`. `original script` is
what `index.json` carries as the reference. Note the 22.05 kHz FLAC-rate WAVs in
this dataset are float PCM, not 16-bit — ffmpeg handles them fine.

## Processing

Both datasets ship 22.05 kHz mono WAV; the clips here were downsampled to
16 kHz mono and encoded as MP3 at 64 kbps — the same shape the extension
uploads, and small enough to keep the repository light.

`index.json` carries the reference transcripts. Kaggle's LJ Speech copy
normalises numbers to words ("1455" → "fourteen fifty-five"), which is what the
speaker says and what an ASR model is expected to produce. Clips were joined mid
paragraph, so sentence breaks were inserted by hand for English: compare word
sequences, not punctuation. Japanese references keep the original punctuation.

Regenerate with ffmpeg if you ever want different clips — nothing here is
generated at runtime.
