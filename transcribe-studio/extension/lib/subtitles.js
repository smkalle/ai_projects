/**
 * Pure formatting helpers shared by the popup, the CLI and the tests.
 * No DOM, no chrome.* — importable from a browser module or Node.
 */

export const MAX_UPLOAD_BYTES = 25 * 1024 * 1024;

/** 2.5 -> "00:00:02,500" (SRT) */
export function srtTime(seconds) {
  return clock(seconds).replace('.', ',');
}

/** 2.5 -> "00:00:02.500" (WebVTT) */
export function vttTime(seconds) {
  return clock(seconds);
}

function clock(seconds) {
  const total = Math.max(0, Number(seconds) || 0);
  const ms = Math.round((total % 1) * 1000);
  const s = Math.floor(total) % 60;
  const m = Math.floor(total / 60) % 60;
  const h = Math.floor(total / 3600);
  return `${pad(h)}:${pad(m)}:${pad(s)}.${String(ms).padStart(3, '0')}`;
}

/** 75.4 -> "1:15" (popup timer) */
export function mmss(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
}

function pad(n) {
  return String(n).padStart(2, '0');
}

/**
 * Group word-level timestamps into caption cues.
 *
 * Cues break on a sentence end, a long pause, a max duration, or a max
 * character count — whichever comes first. That keeps SRT/VTT readable
 * without needing a second alignment model.
 */
export function wordsToCues(words, opts = {}) {
  const maxChars = opts.maxChars ?? 84;
  const maxDuration = opts.maxDuration ?? 7;
  const gap = opts.gap ?? 0.9;

  const cues = [];
  let current = null;

  for (const w of words ?? []) {
    const text = String(w.word ?? '').trim();
    if (!text) continue;
    const start = Number(w.start) || 0;
    const end = Number(w.end) || start;

    if (current) {
      const tooLong = end - current.start > maxDuration;
      const tooWide = current.text.length + 1 + text.length > maxChars;
      const tooQuiet = start - current.end > gap;
      if (tooLong || tooWide || tooQuiet) {
        cues.push(current);
        current = null;
      }
    }

    if (!current) {
      current = { start, end, text };
    } else {
      current.text += ` ${text}`;
      current.end = Math.max(current.end, end);
    }

    // Ignore abbreviations like "Mr." by requiring a few words before the stop.
    if (/[.!?…]["')\]]?$/.test(text) && current.text.split(' ').length >= 4) {
      cues.push(current);
      current = null;
    }
  }

  if (current) cues.push(current);
  return cues;
}

export function toSrt(words) {
  return (
    wordsToCues(words)
      .map((cue, i) => `${i + 1}\n${srtTime(cue.start)} --> ${srtTime(cue.end)}\n${cue.text}`)
      .join('\n\n') + '\n'
  );
}

export function toVtt(words) {
  const body = wordsToCues(words)
    .map((cue) => `${vttTime(cue.start)} --> ${vttTime(cue.end)}\n${cue.text}`)
    .join('\n\n');
  return `WEBVTT\n\n${body}\n`;
}

/** Words joined back into prose; timestamps that are already in `text` win. */
export function wordsToText(words, fallback = '') {
  const joined = (words ?? [])
    .map((w) => String(w.word ?? '').trim())
    .filter(Boolean)
    .join(' ');
  return joined || fallback;
}

/** Lowercased words, punctuation stripped — the unit of comparison for accuracy. */
export function textTokens(text) {
  return String(text ?? '')
    .toLowerCase()
    .replace(/[^\p{L}\p{N}' ]+/gu, ' ')
    .split(/\s+/)
    .filter(Boolean);
}

/**
 * Share of reference words that appear, in order, in the hypothesis.
 *
 * Longest-common-subsequence over normalised words: insensitive to inserted
 * or substituted words, and to punctuation and case. Languages written without
 * spaces (Japanese, Chinese) are compared character by character instead, so
 * the number means something there too. 100 when the reference is empty, so a
 * missing reference never reads as a total failure.
 */
export function wordAccuracy(reference, hypothesis) {
  let ref = textTokens(reference);
  let hyp = textTokens(hypothesis);
  if (!ref.length) return 100;

  if (isUnspaced(reference)) {
    ref = [...ref.join('')];
    hyp = [...hyp.join('')];
  }

  let prev = new Array(hyp.length + 1).fill(0);
  for (let i = 1; i <= ref.length; i += 1) {
    const row = new Array(hyp.length + 1).fill(0);
    for (let j = 1; j <= hyp.length; j += 1) {
      row[j] = ref[i - 1] === hyp[j - 1]
        ? prev[j - 1] + 1
        : Math.max(prev[j], row[j - 1]);
    }
    prev = row;
  }

  return Math.round((prev[hyp.length] / ref.length) * 100);
}

/** CJK text with no spaces — compare characters rather than whitespace tokens. */
function isUnspaced(text) {
  const value = String(text ?? '');
  if (/\s/.test(value.trim())) return false;
  return /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/u.test(value);
}

/**
 * Align a reference transcript against what the model heard.
 *
 * Returns the reference token by token with `matched` flags, the extra words
 * the hypothesis inserted, and the share matched. Tokens keep their original
 * spelling and punctuation; comparison uses `textTokens`, with character-level
 * units for unspaced CJK, exactly like `wordAccuracy`.
 *
 * @returns {{ spaced: boolean, accuracy: number, reference: Array<{text: string, matched: boolean}>, extra: string[] }}
 */
export function diffWords(reference, hypothesis) {
  const spaced = !isUnspaced(reference);
  const ref = units(reference, spaced);
  const hyp = units(hypothesis, spaced);

  const table = Array.from({ length: ref.length + 1 }, () => new Array(hyp.length + 1).fill(0));
  for (let i = 1; i <= ref.length; i += 1) {
    for (let j = 1; j <= hyp.length; j += 1) {
      table[i][j] = ref[i - 1].norm === hyp[j - 1].norm
        ? table[i - 1][j - 1] + 1
        : Math.max(table[i - 1][j], table[i][j - 1]);
    }
  }

  const matchedRef = new Set();
  const matchedHyp = new Set();
  for (let i = ref.length, j = hyp.length; i > 0 && j > 0;) {
    if (ref[i - 1].norm === hyp[j - 1].norm) {
      matchedRef.add(i - 1);
      matchedHyp.add(j - 1);
      i -= 1;
      j -= 1;
    } else if (table[i - 1][j] >= table[i][j - 1]) {
      i -= 1;
    } else {
      j -= 1;
    }
  }

  const referenceOut = ref.map((unit, i) => ({ text: unit.text, matched: matchedRef.has(i) }));
  const extra = hyp.filter((_, i) => !matchedHyp.has(i)).map((unit) => unit.text);

  return {
    spaced,
    accuracy: ref.length ? Math.round((matchedRef.size / ref.length) * 100) : 100,
    reference: referenceOut,
    extra,
  };
}

/** Surface tokens with a normalised key: whitespace words, or CJK characters. */
function units(text, spaced) {
  const value = String(text ?? '');
  if (spaced) {
    return value.split(/\s+/).filter(Boolean).map((token) => ({
      text: token,
      norm: textTokens(token)[0] ?? '',
    }));
  }
  return [...value.replace(/\s+/g, '')].map((char) => ({
    text: char,
    norm: textTokens(char)[0] ?? char.toLowerCase(),
  }));
}
