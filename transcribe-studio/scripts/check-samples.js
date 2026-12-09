#!/usr/bin/env node
/**
 * Validates the bundled sample manifest and files.
 *
 *   node scripts/check-samples.js            # non-zero on any problem
 *   node scripts/check-samples.js --json     # machine-readable
 *
 * Checks:
 *  - index.json is valid JSON and has the required structure
 *  - every sample id is unique and kebab-case
 *  - every referenced .mp3 file exists and is under 1 MB
 *  - every sample has a reference transcript of reasonable length
 *  - every sample has a language code (auto, en, ja, etc.)
 *  - every sample has a positive duration (seconds)
 *  - sources list has dataset, source URL, licence (CC0)
 */
import { readFile, stat } from 'node:fs/promises';
import { URL } from 'node:url';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const __dirname = dirname(fileURLToPath(import.meta.url));
const ROOT = join(__dirname, '..');

const indexArg = process.argv.find((a) => a.startsWith('--index'));
const idx = process.argv.indexOf(indexArg);
const indexPath = (idx >= 0 && idx + 1 < process.argv.length && !process.argv[idx + 1].startsWith('-')) ? process.argv[idx + 1] : (indexArg?.slice(8) || '');
const INDEX = indexPath ? new URL(indexPath, `file://${ROOT}/`) : new URL('../server/web/samples/index.json', import.meta.url);
const SAMPLES_DIR = new URL('../server/web/samples/', import.meta.url);

const args = new Set(process.argv.slice(2));
const wantJson = args.has('--json');

const results = { ok: true, errors: [], warnings: [], samples: 0, sources: 0 };

async function check() {
  let index;
  try {
    index = JSON.parse(await readFile(INDEX, 'utf8'));
  } catch (err) {
    return fail(`index.json: ${err.message}`);
  }

  if (!Array.isArray(index.samples)) return fail('index.samples must be an array');
  if (!Array.isArray(index.sources)) return fail('index.sources must be an array');

  results.sources = index.sources.length;
  for (const src of index.sources) {
    if (!src.dataset || !src.source || !src.license) return fail('source needs dataset, source, license');
    if (!/^https?:\/\//.test(src.source)) return fail(`source URL not absolute: ${src.source}`);
    if (!/CC0/i.test(src.license)) results.warnings.push(`source ${src.dataset}: licence is "${src.license}", not CC0`);
  }

  const ids = new Set();
  for (const sample of index.samples) {
    results.samples += 1;

    if (!/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(sample.id)) return fail(`sample id "${sample.id}" must be kebab-case`);
    if (ids.has(sample.id)) return fail(`duplicate id "${sample.id}"`);
    ids.add(sample.id);

    if (!sample.file || !sample.file.endsWith('.mp3')) return fail(`${sample.id}: file must end in .mp3`);
    if (!sample.label || sample.label.length < 3) return fail(`${sample.id}: label too short`);
    if (!sample.note || sample.note.length < 3) return fail(`${sample.id}: note too short`);
    if (!sample.reference || sample.reference.trim().length < 10) return fail(`${sample.id}: reference transcript too short`);
    if (!sample.language || !/^[a-z]{2,3}$/.test(sample.language)) return fail(`${sample.id}: language must be a short code`);
    if (!Number.isFinite(sample.seconds) || sample.seconds <= 0) return fail(`${sample.id}: seconds must be > 0`);

    let size;
    try {
      const st = await stat(new URL(sample.file, SAMPLES_DIR));
      size = st.size;
    } catch {
      return fail(`${sample.id}: ${sample.file} not found`);
    }
    if (size >= 1024 * 1024) return fail(`${sample.id}: ${sample.file} is ${Math.round(size / 1024)} KB (limit 1 MB)`);
  }

  results.ok = true;
  return results;
}

function fail(msg) {
  results.ok = false;
  results.errors.push(msg);
  return results;
}

check().then((r) => {
  if (wantJson) {
    console.log(JSON.stringify(r, null, 2));
    if (!r.ok) process.exitCode = 1;
  } else if (r.ok) {
    console.log(`OK  ${r.samples} samples, ${r.sources} sources${r.warnings.length ? ` (${r.warnings.length} warning${r.warnings.length > 1 ? 's' : ''})` : ''}`);
    if (r.warnings.length) r.warnings.forEach((w) => console.log(`  ! ${w}`));
  } else {
    console.error(`FAIL  ${r.errors.length} error${r.errors.length > 1 ? 's' : ''}`);
    r.errors.forEach((e) => console.error(`  ✖ ${e}`));
    if (r.warnings.length) r.warnings.forEach((w) => console.error(`  ! ${w}`));
    process.exitCode = 1;
  }
});
