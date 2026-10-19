// The toolbar button opens (or focuses) the runner page. The long-running work
// lives in that page, not here: a service worker is stopped after a few idle
// seconds and could not survive a multi-hour collection.
chrome.action.onClicked.addListener(async () => {
  const url = chrome.runtime.getURL("runner.html");
  const [existing] = await chrome.tabs.query({ url });
  if (existing) {
    await chrome.tabs.update(existing.id, { active: true });
    await chrome.windows.update(existing.windowId, { focused: true });
  } else {
    await chrome.tabs.create({ url });
  }
});
