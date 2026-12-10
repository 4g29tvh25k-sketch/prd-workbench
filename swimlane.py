"""PRD → 业务流程泳道图

与 app.py 解耦：这里只负责「提示词」和「结构化数据 → 自包含 HTML」两件事。
渲染出的 HTML 不依赖外网（无 CDN、无字体外链），下载下来双击就能看。
"""

import json
import re

SWIM_SYSTEM_PROMPT = """你是资深业务流程分析师。把输入的 PRD / 需求文档，梳理成"业务流程泳道图"的结构化数据。

只依据原文，不臆造原文没有的角色、系统、步骤。被 [DEL]...[/DEL] 包裹的内容是已废弃需求，一律不进入图里。

输出必须是严格 JSON，不要 Markdown 代码块，不要任何解释文字：
{
  "title": "流程标题（取原文，没有就用主题概括，不超过 20 字）",
  "lanes": [
    {"name": "角色或系统名", "kind": "role"}
  ],
  "flows": [
    {
      "name": "分支名（只有一条主线时写『主流程』）",
      "nodes": [
        {
          "lane": "角色或系统名，必须与 lanes 里的 name 完全一致",
          "title": "这一步做什么（不超过 14 字）",
          "pre": "前置条件（不超过 40 字，没有就写『无』）",
          "op": "操作动作（不超过 40 字）",
          "res": "结果或去向（不超过 40 字）",
          "type": "start"
        }
      ]
    }
  ],
  "warns": ["原文没写清、需要人工确认的点"]
}

规则（按重要性排序）：
1. lanes 取 3 到 8 个，必须是流程里真实出现的角色、部门或系统。不要虚构"用户"这种原文没有的主体。
2. 每个 flow 的节点 5 到 20 个，严格按发生顺序排列，第一个 type=start，最后一个 type=end，其余 process。
3. 需要判断、审批、分叉的节点，type 写 decision；分叉后的不同路径拆成不同的 flow，各自从头到尾写完整。
4. 原文有明显分支（不同付款方式、不同主体类型、正向与逆向、不同审批结果），每个分支单独一个 flow，不要揉进一条线。
5. 如果原文只是单个线性流程，flows 只放一个，name 写『主流程』。
6. node.lane 必须能在 lanes 里找到；拿不准归到哪个角色，就归到最直接操作它的那个角色。
7. warns 只写原文确实缺失、矛盾、或需要产品确认的点，最多 6 条；没有就返回空数组。
8. 不要输出优先级、用例、测试步骤——这是流程图，不是测试用例。"""

# 颜色轮换，按角色顺序分配（同一蓝灰系的深浅，避免多色块花眼）
_COLORS = ["#1e3a5f", "#2c5282", "#3a6ea5", "#4a7ba7",
           "#2f4b6e", "#557a9e", "#3d5a80", "#6b8299"]

_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root{--bg:#eef2f6;--panel:#fff;--ink:#0f172a;--muted:#64748b;--line:#d7dee8}
*{box-sizing:border-box}
html,body{margin:0;padding:0}
body{font-family:"Noto Sans SC","PingFang SC","Microsoft YaHei",system-ui,-apple-system,sans-serif;
  background:var(--bg);color:var(--ink);-webkit-font-smoothing:antialiased}
header{background:linear-gradient(135deg,#1e3a8a,#2563eb);color:#fff;padding:18px 24px 14px}
header h1{margin:0;font-size:20px;font-weight:700;letter-spacing:.5px}
header p{margin:6px 0 0;font-size:13px;opacity:.88}
.wrap{max-width:1760px;margin:0 auto;padding:16px 20px 40px}
.tabs{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:12px}
.tab{border:1px solid var(--line);background:#fff;color:var(--ink);border-radius:8px;
  padding:9px 14px;font-size:13.5px;font-weight:500;cursor:pointer;transition:.15s}
.tab:hover{border-color:#2563eb;color:#2563eb}
.tab.active{background:#2563eb;border-color:#2563eb;color:#fff}
.hint{color:var(--muted);font-size:12px;margin:0 0 8px}
.swim-wrap{background:#fff;border:1px solid var(--line);border-radius:10px;overflow:auto;
  box-shadow:0 1px 3px rgba(15,23,42,.06)}
.swim{display:flex;position:relative}
.lane-labels{position:sticky;left:0;z-index:20;background:#f8fafc;border-right:2px solid var(--line);flex:none}
.lane-label{display:flex;align-items:center;justify-content:center;text-align:center;
  font-size:13px;font-weight:600;color:#fff;padding:6px;line-height:1.3}
.swim-body{position:relative;flex:none}
.lane-row{position:absolute;left:0;right:0;border-bottom:1px dashed #e2e8f0}
.lane-row.alt{background:#fbfdff}
.edges{position:absolute;inset:0;z-index:5;pointer-events:none}
.node{position:absolute;width:196px;background:#fff;border:1px solid #dbe3ee;border-radius:9px;
  box-shadow:0 2px 6px rgba(15,23,42,.08);border-top:3px solid #94a3b8;z-index:10}
.node.start{border-top-color:#15803d}
.node.process{border-top-color:#2563eb}
.node.decision{border-top-color:#b45309}
.node.end{border-top-color:#0f172a;background:#f8fafc}
.n-head{display:flex;gap:7px;align-items:center;padding:8px 10px 6px;border-bottom:1px solid #eef2f7}
.n-step{flex:none;background:#0f172a;color:#fff;font-size:11px;font-weight:700;border-radius:5px;
  min-width:20px;height:20px;display:flex;align-items:center;justify-content:center;padding:0 4px}
.n-title{font-size:13px;font-weight:700;line-height:1.25}
.n-row{display:flex;gap:7px;padding:6px 10px;font-size:12px;line-height:1.4}
.n-row .tag{flex:none;font-size:10.5px;font-weight:700;border-radius:4px;padding:1px 6px;height:fit-content;margin-top:1px}
.n-row.pre .tag{background:#dbeafe;color:#1d4ed8}
.n-row.op .tag{background:#e2e8f0;color:#1e293b}
.n-row.res .tag{background:#dcfce7;color:#15803d}
.n-row.pre{color:#1e40af}
.n-row.op{color:#0f172a}
.n-row.res{color:#166534}
.n-row+.n-row{border-top:1px dashed #f1f5f9}
.warnbox{margin-top:12px;background:#fffbeb;border:1px solid #fcd34d;border-radius:10px;padding:12px 16px;font-size:13px}
.warnbox h3{margin:0 0 7px;font-size:13.5px;color:#92400e}
.warnbox ul{margin:0;padding-left:18px;line-height:1.7;color:#78350f}
.empty{padding:40px;text-align:center;color:var(--muted)}
@media(max-width:640px){.wrap{padding:12px}header{padding:14px 16px}.node{width:180px}}
</style>
</head>
<body>
<header>
  <h1>__TITLE__</h1>
  <p>由 PRD 自动生成 · 流程从左到右，左侧角色栏固定 · 关键分支请人工复核</p>
</header>
<div class="wrap">
  <div class="tabs" id="tabs"></div>
  <p class="hint" id="hint">流程方向为从左到右；图较宽时可在图内左右滑动。</p>
  <div class="swim-wrap" id="swimWrap"></div>
  <div class="warnbox" id="warnBox" style="display:none"></div>
</div>
<script>
var DATA = __DATA__;
var COL_W = 216, NODE_W = 196, ROW_H = 206, LABEL_W = 104, PAD_T = 16, ANCHOR = 78;
var COLORS = __COLORS__;

function esc(s){
  return String(s == null ? '' : s).replace(/[&<>"']/g, function(c){
    return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];
  });
}
function laneColor(i){ return COLORS[i % COLORS.length]; }

function renderFlow(idx){
  var flows = DATA.flows || [];
  var lanes = DATA.lanes || [];
  if(!flows.length){ document.getElementById('swimWrap').innerHTML = '<div class="empty">没有解析到流程节点</div>'; return; }
  var f = flows[idx] || flows[0];
  var nodes = f.nodes || [];

  var li = {};
  lanes.forEach(function(l, i){ li[l.name] = i; });

  var H = Math.max(lanes.length * ROW_H + PAD_T * 2, 260);
  var bodyW = Math.max(nodes.length * COL_W + 40, 760);
  var W = LABEL_W + bodyW;

  var h = '<div class="swim" style="width:' + W + 'px;height:' + H + 'px">';
  h += '<div class="lane-labels" style="width:' + LABEL_W + 'px;height:' + H + 'px">';
  lanes.forEach(function(l, i){
    h += '<div class="lane-label" style="height:' + ROW_H + 'px;background:' + laneColor(i) + '">' + esc(l.name) + '</div>';
  });
  h += '</div>';

  h += '<div class="swim-body" style="width:' + bodyW + 'px;height:' + H + 'px">';
  lanes.forEach(function(l, i){
    h += '<div class="lane-row' + (i % 2 ? ' alt' : '') + '" style="top:' + (PAD_T + i * ROW_H) + 'px;height:' + ROW_H + 'px"></div>';
  });

  // 连线
  var svg = '<svg class="edges" width="' + bodyW + '" height="' + H + '">';
  svg += '<defs><marker id="arw" markerWidth="9" markerHeight="9" refX="7" refY="3" orient="auto">' +
         '<path d="M0,0 L0,6 L8,3 z" fill="#94a3b8"/></marker></defs>';
  for(var i = 0; i < nodes.length - 1; i++){
    var a = nodes[i], b = nodes[i + 1];
    var ra = li[a.lane], rb = li[b.lane];
    if(ra === undefined) ra = 0;
    if(rb === undefined) rb = 0;
    var y1 = PAD_T + ra * ROW_H + ANCHOR;
    var y2 = PAD_T + rb * ROW_H + ANCHOR;
    var x1 = i * COL_W + 14 + NODE_W;
    var x2 = (i + 1) * COL_W + 14;
    var mx = (x1 + x2) / 2;
    var d = (Math.abs(y1 - y2) < 2)
      ? 'M' + x1 + ' ' + y1 + ' H' + x2
      : 'M' + x1 + ' ' + y1 + ' H' + mx + ' V' + y2 + ' H' + x2;
    svg += '<path d="' + d + '" fill="none" stroke="#94a3b8" stroke-width="1.6" marker-end="url(#arw)"/>';
  }
  svg += '</svg>';
  h += svg;

  // 节点
  nodes.forEach(function(n, i){
    var row = li[n.lane];
    if(row === undefined) row = 0;
    var left = i * COL_W + 14;
    var top = PAD_T + row * ROW_H + 10;
    var t = (n.type || 'process');
    h += '<div class="node ' + esc(t) + '" style="left:' + left + 'px;top:' + top + 'px">';
    h += '<div class="n-head"><span class="n-step">' + (i + 1) + '</span><span class="n-title">' + esc(n.title || '') + '</span></div>';
    if(n.pre) h += '<div class="n-row pre"><span class="tag">前置</span><span>' + esc(n.pre) + '</span></div>';
    if(n.op)  h += '<div class="n-row op"><span class="tag">操作</span><span>' + esc(n.op) + '</span></div>';
    if(n.res) h += '<div class="n-row res"><span class="tag">结果</span><span>' + esc(n.res) + '</span></div>';
    h += '</div>';
  });

  h += '</div></div>';
  document.getElementById('swimWrap').innerHTML = h;
}

function boot(){
  var flows = DATA.flows || [];
  var tabs = document.getElementById('tabs');
  if(flows.length > 1){
    flows.forEach(function(f, i){
      var d = document.createElement('div');
      d.className = 'tab' + (i === 0 ? ' active' : '');
      d.textContent = f.name || ('分支' + (i + 1));
      d.onclick = function(){
        [].forEach.call(tabs.children, function(x){ x.classList.remove('active'); });
        d.classList.add('active');
        renderFlow(i);
      };
      tabs.appendChild(d);
    });
  } else {
    tabs.style.display = 'none';
  }
  renderFlow(0);

  var warns = DATA.warns || [];
  if(warns.length){
    var w = document.getElementById('warnBox');
    w.style.display = 'block';
    w.innerHTML = '<h3>需要人工确认</h3><ul>' +
      warns.map(function(x){ return '<li>' + esc(x) + '</li>'; }).join('') + '</ul>';
  }
}
boot();
</script>
</body>
</html>
"""


def _clean_str(v, limit=80):
    s = str(v or "").strip()
    s = re.sub(r"\s+", " ", s)
    return s[:limit]


def normalize(data: dict) -> dict:
    """把模型输出收敛成渲染器能吃的形状，缺字段补默认值。"""
    if not isinstance(data, dict):
        raise ValueError("模型未返回 JSON 对象")

    title = _clean_str(data.get("title") or "业务流程泳道图", 60) or "业务流程泳道图"

    raw_lanes = data.get("lanes") or []
    lanes, seen = [], set()
    for item in raw_lanes:
        name = _clean_str(item.get("name") if isinstance(item, dict) else item, 24)
        if name and name not in seen:
            seen.add(name)
            lanes.append({"name": name})
        if len(lanes) >= 8:
            break
    if not lanes:
        raise ValueError("模型没有给出任何角色泳道")

    lane_names = {l["name"] for l in lanes}

    flows = []
    for fi, f in enumerate(data.get("flows") or []):
        if not isinstance(f, dict):
            continue
        nodes = []
        for n in (f.get("nodes") or []):
            if not isinstance(n, dict):
                continue
            lane = _clean_str(n.get("lane"), 24)
            if lane not in lane_names:
                # 模型偶尔写了个不在 lanes 里的角色，收敛到第一条泳道而不是整张图报废
                lane = lanes[0]["name"]
            t = str(n.get("type") or "process").strip().lower()
            if t not in ("start", "process", "decision", "end"):
                t = "process"
            nodes.append({
                "lane": lane,
                "title": _clean_str(n.get("title"), 28),
                "pre": _clean_str(n.get("pre"), 80),
                "op": _clean_str(n.get("op"), 80),
                "res": _clean_str(n.get("res"), 80),
                "type": t,
            })
            if len(nodes) >= 24:
                break
        if len(nodes) >= 2:
            flows.append({"name": _clean_str(f.get("name") or f"分支{fi + 1}", 30), "nodes": nodes})
        if len(flows) >= 8:
            break

    if not flows:
        raise ValueError("模型没有给出可用的流程节点")

    # 首尾类型兜底
    for f in flows:
        if f["nodes"][0]["type"] != "start":
            f["nodes"][0]["type"] = "start"
        if f["nodes"][-1]["type"] != "end":
            f["nodes"][-1]["type"] = "end"

    warns = []
    for w in (data.get("warns") or []):
        s = _clean_str(w, 160)
        if s:
            warns.append(s)
        if len(warns) >= 8:
            break

    return {"title": title, "lanes": lanes, "flows": flows, "warns": warns}


def build_html(data: dict) -> bytes:
    d = normalize(data)
    payload = json.dumps(d, ensure_ascii=False).replace("</", "<\\/")
    safe_title = (d["title"] or "业务流程泳道图").replace("<", "&lt;").replace(">", "&gt;")
    html = (_HTML
            .replace("__TITLE__", safe_title)
            .replace("__COLORS__", json.dumps(_COLORS))
            .replace("__DATA__", payload))
    return html.encode("utf-8")


def stats(data: dict) -> dict:
    """给日志和前端展示用的规模统计。"""
    d = normalize(data)
    return {
        "lanes": len(d["lanes"]),
        "flows": len(d["flows"]),
        "nodes": sum(len(f["nodes"]) for f in d["flows"]),
    }
