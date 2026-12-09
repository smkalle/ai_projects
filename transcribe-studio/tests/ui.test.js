import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const read = (path) => readFile(new URL(`../${path}`, import.meta.url), 'utf8');

test('the popup has a Help link that opens the proxy docs', async () => {
  const html = await read('extension/popup.html');
  const js = await read('extension/popup.js');

  assert.match(html, /id="docsLink"[^>]*>Help</);
  assert.match(js, /\$\('docsLink'\)\.addEventListener\('click'/, 'the link must not be a dead anchor');
  assert.match(js, /settings\.proxyUrl[\s\S]{0,80}\/docs/, 'docs URL follows the configured proxy');
  assert.match(js, /chrome\.tabs\.create\(\{ url \}\)/, 'a popup link needs tabs.create, not navigation');
});

test('the preview harness stubs tabs.create so the Help link is clickable offline', async () => {
  const preview = await read('scripts/preview.js');
  assert.match(preview, /tabs: \{[\s\S]{0,160}create:/);
});

test('both surfaces style the help affordance instead of leaving it unstyled', async () => {
  assert.match(await read('server/web/uploader.css'), /\.help\s*\{/);
  assert.match(await read('extension/popup.css'), /\.foot-links\s*\{/);
});

test('the form is reachable and understandable with a keyboard and a screen reader', async () => {
  const html = await read('server/web/index.html');
  const css = await read('server/web/uploader.css');
  const js = await read('server/web/uploader.js');

  assert.match(html, /<a class="skip" href="#main">Skip to content<\/a>/, 'first stop is a skip link');
  assert.match(html, /<main class="card" id="main" tabindex="-1">/, 'skip target is focusable');
  assert.match(html, /id="file"[^>]*aria-describedby="dropSub"/, 'the file input explains itself');
  assert.match(html, /role="group" aria-labelledby="modeLabel"/, 'the segmented control is a group');
  assert.match(html, /id="result" hidden tabindex="-1"/, 'results can take focus');
  assert.match(html, /aria-live="polite" aria-atomic="true"/, 'status is announced as a whole');

  assert.match(js, /setAttribute\('aria-busy', 'true'\)/, 'the form reports work in progress');
  assert.match(js, /removeAttribute\('aria-busy'\)/, 'and clears it afterwards');
  assert.match(js, /\$\('result'\)\.focus\(/, 'focus moves to the result');

  assert.match(css, /\.visually-hidden\s*\{/, 'screen-reader-only utility exists');
  assert.match(css, /\.drop:focus-within\s*\{/, 'the drop zone shows keyboard focus');
  assert.match(css, /\.segmented input:focus-visible \+ span\s*\{/, 'the segmented control shows keyboard focus');
  assert.match(css, /prefers-reduced-motion: reduce/, 'motion can be reduced');
});

test('a long request can be cancelled and a failed one retried', async () => {
  const html = await read('server/web/index.html');
  const js = await read('server/web/uploader.js');

  assert.match(html, /id="cancel" hidden>Cancel</, 'cancel starts hidden');
  assert.match(html, /id="retry" hidden>Try again</, 'retry starts hidden');
  assert.match(html, /id="statusHint" hidden/, 'hint line starts hidden');

  assert.match(js, /new AbortController\(\)/, 'requests are abortable');
  assert.match(js, /signal: controller\.signal/, 'the signal reaches fetch');
  assert.match(js, /state\.cancelReason = 'user'/, 'user cancel is distinguished');
  assert.match(js, /state\.cancelReason = 'timeout'/, 'timeouts are distinguished');
  assert.match(js, /REQUEST_LIMIT_MS/, 'there is an upper bound');
  assert.match(js, /describeError\(err\)/, 'errors go through the shared mapper');
  assert.match(js, /link\.href = DOCS_URL/, 'the hint links to the docs');
  assert.match(js, /DOCS_URL = '\/docs#troubleshooting'/, 'and specifically to the troubleshooting table');
});

test('primary controls meet the touch-target floor and phones get their own layout', async () => {
  const css = await read('server/web/uploader.css');
  const audit = await read('scripts/audit-viewport.js');

  assert.match(css, /button \{[^}]*min-height: 40px/, 'buttons are at least 40px tall');
  assert.match(css, /select \{[^}]*min-height: 40px/, 'selects are at least 40px tall');
  assert.match(css, /pointer: coarse/, 'coarse pointers get larger controls');
  assert.match(css, /max-width: 400px/, 'small phones get a tuned layout');
  assert.match(css, /overflow-wrap: anywhere/, 'long file names cannot push the layout');
  assert.match(audit, /scrollWidth > report\.viewport/, 'the audit checks horizontal overflow');
});

test('the reference block shows which words differ, not just a percentage', async () => {
  const html = await read('server/web/index.html');
  const js = await read('server/web/uploader.js');
  const css = await read('server/web/uploader.css');

  assert.match(html, /id="referenceDiff"/);
  assert.match(html, /id="referenceScore"/);
  assert.match(html, /id="referenceExtra"/);
  assert.match(js, /import \{ diffWords,/, 'the shared differ is imported');
  assert.match(js, /word\.matched \? 'hit' : 'miss'/, 'matched and missing words are distinguished');
  assert.match(js, /Heard but not in the reference/, 'insertions are listed');
  assert.match(css, /\.diff \.miss/, 'missing words are styled');
});

test('the popup uses shared errors, diffWords, and has cancel/retry', async () => {
  const js = await read('extension/popup.js');
  const html = await read('extension/popup.html');

  assert.match(js, /import \{ describeError \} from '\.\/lib\/errors\.js'/, 'shared error mapper imported');
  assert.match(js, /import \{ diffWords,/, 'diffWords imported');
  assert.match(js, /uploadController/, 'abort controller state exists');
  assert.match(js, /new AbortController\(\)/, 'requests are abortable');
  assert.match(js, /signal/, 'signal passed to fetch');
  assert.match(js, /describeError\(err\)/, 'errors go through the shared mapper');
  assert.match(js, /docs#troubleshooting/, 'errors deep-link to troubleshooting');
  assert.match(js, /renderReferenceDiff/, 'reference diff is rendered');
  assert.match(html, /id="referenceDiff"/, 'diff container in HTML');
  assert.match(html, /id="referenceScore"/, 'score element in HTML');
  assert.match(html, /id="referenceExtra"/, 'extra words container in HTML');
  assert.match(js, /cancelUpload/, 'cancel button created in JS');
});
