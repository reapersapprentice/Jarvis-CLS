let ws = null;
let token = null;

chrome.storage.local.get(['jarvis_token'], (r) => { token = r.jarvis_token || ''; });

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === 'context') {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: 'context', ...msg }));
    }
    sendResponse({ ok: true });
  } else if (msg.type === 'connect' && msg.token) {
    connect(msg.token);
    sendResponse({ ok: true });
  }
  return true;
});

function connect(tok) {
  if (ws) ws.close();
  token = tok;
  ws = new WebSocket('ws://127.0.0.1:8765/ws');
  ws.onopen = () => {
    ws.send(JSON.stringify({ type: 'auth', token: token }));
  };
  ws.onmessage = (e) => {
    const d = JSON.parse(e.data);
    if (d.type === 'auth' && d.ok) {
      chrome.storage.local.set({ jarvis_token: token });
    }
  };
  ws.onclose = () => { setTimeout(() => connect(token), 5000); };
}

function ensureConnected() {
  if (token && (!ws || ws.readyState !== WebSocket.OPEN)) connect(token);
}
