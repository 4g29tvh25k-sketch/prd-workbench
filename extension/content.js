// 在飞书文档页面里抓正文和画板截图
// 只读操作：遍历 DOM 取文本、canvas 导出图片，不改页面

function pickRoot() {
  // 飞书文档正文容器，选择器会随版本变，按优先级试；取文本量最大的那个
  var sels = [
    ".docx-editor",
    '[class*="docx-editor"]',
    '[class*="docx-content"]',
    '[class*="docx-page"]',
    '[class*="editor-content"]',
    ".page-block",
    "main",
    "article"
  ];
  var best = null;
  var bestLen = 0;
  for (var i = 0; i < sels.length; i++) {
    var el = document.querySelector(sels[i]);
    if (!el) continue;
    var len = (el.innerText || "").length;
    if (len > bestLen) {
      best = el;
      bestLen = len;
    }
  }
  if (best && bestLen > 200) return best;
  return document.body;
}

function cleanText(root) {
  var raw = (root && root.innerText) || "";
  return raw
    .replace(/\u00a0/g, " ")
    .replace(/[ \t]+\n/g, "\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function grabBoards() {
  var out = [];
  var canvases = document.querySelectorAll("canvas");
  for (var i = 0; i < canvases.length; i++) {
    var c = canvases[i];
    try {
      if (!c.width || !c.height) continue;
      if (c.width < 240 || c.height < 120) continue;
      var url = c.toDataURL("image/png");
      if (url && url.length > 6000) out.push(url);
    } catch (e) {
      // canvas 被污染或跨域，跳过
    }
  }
  return out.slice(0, 8);
}

chrome.runtime.onMessage.addListener(function (msg, sender, sendResponse) {
  if (msg && msg.type === "GRAB") {
    try {
      var root = pickRoot();
      var text = cleanText(root);
      sendResponse({
        ok: true,
        title: document.title || "",
        text: text,
        images: grabBoards(),
        url: location.href
      });
    } catch (e) {
      sendResponse({ ok: false, error: String(e) });
    }
  }
  return true;
});
