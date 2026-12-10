var $ = function (id) { return document.getElementById(id); };

function setStatus(text, cls) {
  var el = $("status");
  el.textContent = text || "";
  el.className = "status" + (cls ? " " + cls : "");
}

// 恢复上次配置
chrome.storage.local.get(["endpoint", "token", "kind"], function (v) {
  if (v.endpoint) $("endpoint").value = v.endpoint;
  if (v.token) $("token").value = v.token;
  if (v.kind) $("kind").value = v.kind;
});

$("go").addEventListener("click", function () {
  var endpoint = ($("endpoint").value || "").trim().replace(/\/+$/, "");
  var token = ($("token").value || "").trim();
  var kind = $("kind").value;

  chrome.storage.local.set({ endpoint: endpoint, token: token, kind: kind });

  if (!endpoint) return setStatus("先填服务地址", "err");
  if (!token) return setStatus("先填桥接令牌", "err");

  $("go").disabled = true;
  setStatus("正在抓取页面…");

  chrome.tabs.query({ active: true, currentWindow: true }, function (tabs) {
    var tab = tabs && tabs[0];
    if (!tab || !tab.id) {
      $("go").disabled = false;
      return setStatus("拿不到当前标签页", "err");
    }

    chrome.tabs.sendMessage(tab.id, { type: "GRAB" }, function (resp) {
      if (chrome.runtime.lastError || !resp) {
        $("go").disabled = false;
        return setStatus("页面没响应。确认当前是飞书文档页，然后刷新一次再试。", "err");
      }
      if (!resp.ok) {
        $("go").disabled = false;
        return setStatus("抓取失败：" + (resp.error || "未知错误"), "err");
      }
      if (!resp.text || resp.text.length < 50) {
        $("go").disabled = false;
        return setStatus("抓到的正文太短，可能不是文档正文页。", "err");
      }

      setStatus("抓到 " + resp.text.length + " 字、" + resp.images.length + " 张画板截图，提交中…");

      fetch(endpoint + "/api/ingest", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Bridge-Token": token
        },
        body: JSON.stringify({
          title: resp.title,
          text: resp.text,
          url: resp.url,
          kind: kind,
          images: resp.images
        })
      })
        .then(function (r) { return r.json().then(function (j) { return { status: r.status, body: j }; }); })
        .then(function (res) {
          $("go").disabled = false;
          if (res.status !== 200) {
            return setStatus("服务返回：" + (res.body && res.body.error ? res.body.error : res.status), "err");
          }
          setStatus("已提交（任务 " + res.body.job_id.slice(0, 8) + "），生成中…", "ok");
          pollJob(endpoint, token, res.body.job_id, kind);
        })
        .catch(function (e) {
          $("go").disabled = false;
          setStatus("连不上本地服务：" + String(e) + "。确认服务已启动、端口对。", "err");
        });
    });
  });
});

// 轮询任务，完成后直接下载产物，不用打开服务页面
function pollJob(endpoint, token, jid, kind) {
  var tries = 0;
  function tick() {
    tries++;
    if (tries > 150) {
      $("go").disabled = false;
      setStatus("等太久了，去服务页面按任务号 " + jid.slice(0, 8) + " 看结果", "err");
      return;
    }
    fetch(endpoint + "/api/job/" + jid)
      .then(function (r) { return r.json(); })
      .then(function (j) {
        if (j.status === "running") {
          setStatus("生成中… 已等 " + tries * 2 + " 秒", "");
          setTimeout(tick, 2000);
          return;
        }
        $("go").disabled = false;
        if (j.status === "error") {
          setStatus("生成失败：" + (j.error || "未知错误"), "err");
          return;
        }
        var suffix = kind === "swimlane" ? ".html" : ".xmind";
        var url = endpoint + "/download/" + jid + suffix;
        setStatus("生成完成，开始下载…", "ok");
        chrome.downloads.download({ url: url }, function () {
          if (chrome.runtime.lastError) {
            setStatus("下载失败：" + chrome.runtime.lastError.message + "，可到 " + endpoint + "/download/" + jid + suffix + " 手动下", "err");
            return;
          }
          setStatus(
            "完成。" + (kind === "swimlane"
              ? "已下载 HTML，双击打开看泳道图。"
              : "已下载 XMind，用 XMind 打开。"),
            "ok"
          );
        });
      })
      .catch(function () { setTimeout(tick, 3000); });
  }
  setTimeout(tick, 2000);
}
