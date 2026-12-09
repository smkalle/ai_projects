import test from 'node:test';
import assert from 'node:assert/strict';
import { mmss, srtTime, textTokens, toSrt, toVtt, vttTime, wordAccuracy, wordsToCues } from '../extension/lib/subtitles.js';

const WORDS = [
  { word: 'I', start: 0.32, end: 0.4 },
  { word: 'speak', start: 0.4, end: 0.72 },
  { word: 'only', start: 0.72, end: 1.04 },
  { word: 'one', start: 1.04, end: 1.2 },
  { word: 'language,', start: 1.2, end: 1.84 },
  { word: 'and', start: 1.84, end: 2.0 },
  { word: 'it\'s', start: 2.0, end: 2.16 },
  { word: 'not', start: 2.16, end: 2.4 },
  { word: 'my', start: 2.4, end: 2.56 },
  { word: 'own,', start: 2.56, end: 2.96 },
  { word: 'but', start: 3.2, end: 3.44 },
  { word: 'the', start: 3.44, end: 3.52 },
  { word: 'poet', start: 3.52, end: 3.92 },
  { word: 'is', start: 3.92, end: 4.08 },
  { word: 'the', start: 4.08, end: 4.16 },
  { word: 'man', start: 4.16, end: 4.4 },
  { word: 'of', start: 4.4, end: 4.64 },
  { word: 'metaphor.', start: 4.64, end: 5.12 },
];

test('srtTime formats hours, minutes, seconds and milliseconds', () => {
  assert.equal(srtTime(0), '00:00:00,000');
  assert.equal(srtTime(2.5), '00:00:02,500');
  assert.equal(srtTime(3661.004), '01:01:01,004');
  assert.equal(srtTime(-3), '00:00:00,000');
});

test('vttTime uses a dot', () => {
  assert.equal(vttTime(2.5), '00:00:02.500');
  assert.equal(vttTime(59.999), '00:00:59.999');
});

test('mmss is the popup timer format', () => {
  assert.equal(mmss(0), '0:00');
  assert.equal(mmss(9.9), '0:09');
  assert.equal(mmss(75.4), '1:15');
  assert.equal(mmss(600), '10:00');
});

test('wordsToCues breaks on a long pause', () => {
  const words = [
    { word: 'hello', start: 0, end: 0.5 },
    { word: 'there', start: 0.5, end: 0.9 },
    { word: 'again', start: 2.4, end: 2.9 },
  ];
  const cues = wordsToCues(words, { gap: 0.9 });
  assert.equal(cues.length, 2);
  assert.equal(cues[0].text, 'hello there');
  assert.deepEqual(cues[1], { start: 2.4, end: 2.9, text: 'again' });
});

test('wordsToCues breaks on sentence punctuation', () => {
  const words = [
    { word: 'This', start: 0, end: 0.3 },
    { word: 'is', start: 0.3, end: 0.4 },
    { word: 'one', start: 0.4, end: 0.6 },
    { word: 'sentence.', start: 0.6, end: 1.1 },
    { word: 'This', start: 1.2, end: 1.4 },
    { word: 'is', start: 1.4, end: 1.5 },
    { word: 'another?', start: 1.5, end: 1.9 },
  ];
  const cues = wordsToCues(words);
  assert.equal(cues.length, 2);
  assert.ok(cues[0].text.endsWith('sentence.'));
  assert.ok(cues[1].text.endsWith('another?'));
});

test('wordsToCues respects max duration', () => {
  const words = Array.from({ length: 30 }, (_, i) => ({
    word: `w${i}`,
    start: i * 0.5,
    end: i * 0.5 + 0.4,
  }));
  const cues = wordsToCues(words, { maxDuration: 3, maxChars: 1000, gap: 10 });
  assert.ok(cues.every((c) => c.end - c.start <= 3.5));
  assert.ok(cues.length > 1);
});

test('toSrt produces a numbered, timestamped block', () => {
  const srt = toSrt(WORDS.slice(0, 5));
  const lines = srt.trim().split('\n');
  assert.equal(lines[0], '1');
  assert.match(lines[1], /^00:00:00,320 --> 00:00:01,840$/);
  assert.equal(lines[2], 'I speak only one language,');
  assert.ok(srt.endsWith('\n'));
});

test('toVtt starts with the WEBVTT header', () => {
  const vtt = toVtt(WORDS);
  assert.ok(vtt.startsWith('WEBVTT\n\n'));
  assert.match(vtt, /00:00:00\.320 --> /);
});

test('empty or missing words never throw', () => {
  assert.equal(toSrt([]).trim(), '');
  assert.equal(toSrt(undefined).trim(), '');
  assert.ok(toVtt(undefined).startsWith('WEBVTT'));
  assert.deepEqual(wordsToCues(undefined), []);
});

test('textTokens lowercases and drops punctuation', () => {
  assert.deepEqual(textTokens('Hello, World!  1455'), ['hello', 'world', '1455']);
  assert.deepEqual(textTokens("don't stop"), ["don't", 'stop']);
  assert.deepEqual(textTokens(undefined), []);
});

test('wordAccuracy measures reference words found in order', () => {
  const ref = 'The invention of movable metal letters';
  assert.equal(wordAccuracy(ref, ref), 100);
  assert.equal(wordAccuracy(ref, 'the invention of movable metal letters'), 100, 'case and punctuation are ignored');
  assert.equal(wordAccuracy(ref, 'The invention of metal letters'), 83, 'five of six reference words survive');
  assert.equal(wordAccuracy(ref, 'completely different'), 0);
  assert.equal(wordAccuracy('', 'anything'), 100, 'no reference means nothing to miss');
});

test('wordAccuracy compares characters for unspaced languages', () => {
  const ref = '津田の顔には苦笑の裡に';
  assert.equal(wordAccuracy(ref, ref), 100);
  assert.equal(wordAccuracy(ref, '津田の顔には苦笑の裡'), 91, 'ten of eleven characters survive');
  assert.equal(wordAccuracy(ref, 'まったく違う'), 0, 'nothing in common');
  assert.equal(wordAccuracy('hello world', 'hello world'), 100, 'spaced text still uses words');
});

import { diffWords } from '../extension/lib/subtitles.js';

test('diffWords marks every token when the transcript is exact', () => {
  const diff = diffWords('Hello, world!', 'hello world');
  assert.equal(diff.accuracy, 100);
  assert.equal(diff.spaced, true);
  assert.deepEqual(diff.reference, [
    { text: 'Hello,', matched: true },
    { text: 'world!', matched: true },
  ]);
  assert.deepEqual(diff.extra, []);
});

test('diffWords names the substituted word on both sides', () => {
  const diff = diffWords('the cat sat', 'the bat sat');
  assert.equal(diff.accuracy, 67);
  assert.deepEqual(diff.reference.map((w) => w.matched), [true, false, true]);
  assert.deepEqual(diff.extra, ['bat']);
});

test('insertions do not lower recall but are reported as extra', () => {
  const diff = diffWords('the cat', 'the big cat');
  assert.equal(diff.accuracy, 100);
  assert.deepEqual(diff.extra, ['big']);
});

test('deletions are marked and lower the score', () => {
  const diff = diffWords('the cat sat', 'the sat');
  assert.equal(diff.accuracy, 67);
  assert.deepEqual(diff.reference.map((w) => w.matched), [true, false, true]);
  assert.deepEqual(diff.extra, []);
});

test('diffWords compares CJK by character and agrees with wordAccuracy', () => {
  const diff = diffWords('今日は晴れです', '今日は雨です');
  assert.equal(diff.spaced, false);
  assert.equal(diff.accuracy, 71);
  assert.equal(diff.accuracy, wordAccuracy('今日は晴れです', '今日は雨です'));
  assert.deepEqual(diff.reference.map((w) => w.text).join(''), '今日は晴れです');
  assert.deepEqual(diff.extra, ['雨']);
});

test('an empty reference is a full match with no reference tokens', () => {
  const diff = diffWords('', 'anything at all');
  assert.equal(diff.accuracy, 100);
  assert.deepEqual(diff.reference, []);
});
