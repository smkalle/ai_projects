/**
 * Service worker: owns the offscreen document that actually records audio,
 * and reflects recording state on the toolbar badge.
 *
 * The popup can close at any moment, so all recording state lives in
 * chrome.storage.session and the offscreen document keeps running.
 */

const OFFSCREEN_URL = 'offscreen.html';
const STATE_KEY = 'state';

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg?.type !== 'rec' || msg.target === 'offscreen') return undefined;

  (async () => {
    await ensureOffscreen();
    const reply = await chrome.runtime.sendMessage({ ...msg, target: 'offscreen' });
    sendResponse(reply ?? { ok: false, error: 'No response from recorder' });
  })().catch((err) => sendResponse({ ok: false, error: err.message }));

  return true; // async response
});

chrome.runtime.onInstalled.addListener(() => {
  chrome.action.setBadgeBackgroundColor({ color: '#e5484d' });
});

chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== 'session' || !changes[STATE_KEY]) return;
  const status = changes[STATE_KEY].newValue?.status;
  const badge = status === 'recording' ? 'REC' : status === 'processing' ? '···' : '';
  chrome.action.setBadgeText({ text: badge }).catch(() => {});
});

async function ensureOffscreen() {
  if (chrome.offscreen.hasDocument && (await chrome.offscreen.hasDocument())) return;
  try {
    await chrome.offscreen.createDocument({
      url: OFFSCREEN_URL,
      reasons: ['USER_MEDIA'],
      justification: 'Record microphone or tab audio so it can be transcribed.',
    });
  } catch (err) {
    // createDocument races when two clicks land together; a single document
    // already existing is exactly the state we want.
    if (!/single offscreen document/i.test(err.message)) throw err;
  }
}
