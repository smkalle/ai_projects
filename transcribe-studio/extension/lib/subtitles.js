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
