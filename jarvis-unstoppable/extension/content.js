function getVisibleText() {
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const parts = [];
  let node;
  while ((node = walker.nextNode())) {
    const t = node.textContent.trim();
    if (t) parts.push(t);
  }
  return parts.join(' ').slice(0, 10000);
}

function sendContext() {
  const selected = window.getSelection ? window.getSelection().toString() : '';
  chrome.runtime.sendMessage({
    type: 'context',
    url: window.location.href,
    title: document.title || '',
    selected_text: selected,
    visible_text: getVisibleText()
  });
}

document.addEventListener('selectionchange', () => { sendContext(); });
document.addEventListener('scroll', () => { sendContext(); }, { passive: true });
setInterval(sendContext, 5000);
