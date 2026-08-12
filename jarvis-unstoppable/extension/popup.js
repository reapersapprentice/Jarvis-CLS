document.getElementById('save').onclick = () => {
  const token = document.getElementById('token').value.trim();
  if (!token) {
    document.getElementById('status').textContent = 'Enter a token.';
    return;
  }
  chrome.storage.local.set({ jarvis_token: token }, () => {
    document.getElementById('status').textContent = 'Saved. Connecting...';
    chrome.runtime.sendMessage({ type: 'connect', token });
  });
};

chrome.storage.local.get(['jarvis_token'], (r) => {
  if (r.jarvis_token) document.getElementById('token').value = r.jarvis_token;
});
