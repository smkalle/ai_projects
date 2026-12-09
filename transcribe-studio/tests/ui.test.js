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
