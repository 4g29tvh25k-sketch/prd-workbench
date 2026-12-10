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
          "type": "start",
          "branches": [
            {"label": "是", "goto": "分支名，必须是某个 flow 的 name"},
            {"label": "否", "goto": "分支名，必须是某个 flow 的 name"}
          ]
        }
      ]
    }
  ],
  "warns": ["原文没写清、需要人工确认的点"]
}

规则（按重要性排序）：
1. lanes 取 3 到 8 个，必须是流程里真实出现的角色、部门或系统。不要虚构"用户"这种原文没有的主体。
2. 每个 flow 的节点 5 到 20 个，严格按发生顺序排列，第一个 type=start，最后一个 type=end，其余 process。
3. 需要判断、审批、分叉的节点，type 写 decision，并用 branches 标出两个出口：每个出口写清条件（label）和去往哪个 flow（goto）。
   分叉后的不同路径拆成不同的 flow，各自从头到尾写完整；goto 必须等于某个 flow 的 name。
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
.n-head{display:flex;gap:7px;align-items:flex-start;padding:7px 10px 5px;border-bottom:1px solid #eef2f7}
.n-step{flex:none;background:#0f172a;color:#fff;font-size:11px;font-weight:700;border-radius:5px;
  min-width:20px;height:20px;display:flex;align-items:center;justify-content:center;padding:0 4px}
.n-title{font-size:13px;font-weight:700;line-height:1.25;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.n-row{display:flex;gap:7px;padding:5px 10px;font-size:12px;line-height:1.4}
.n-row .tag{flex:none;font-size:10.5px;font-weight:700;border-radius:4px;padding:1px 6px;height:fit-content;margin-top:1px}
.n-row.pre .tag{background:#dbeafe;color:#1d4ed8}
.n-row.op .tag{background:#e2e8f0;color:#1e293b}
.n-row.res .tag{background:#dcfce7;color:#15803d}
.n-row.pre{color:#1e40af}
.n-row.op{color:#0f172a}
.n-row.res{color:#166534}
.n-row+.n-row{border-top:1px dashed #f1f5f9}
.n-row>span:last-child{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.n-branches{display:flex;flex-wrap:wrap;gap:5px;padding:5px 10px 6px;border-top:1px solid #eef2f7}
.br{display:inline-flex;align-items:center;gap:3px;font-size:11px;line-height:1.35;background:#fef3c7;
  color:#92400e;border:1px solid #fcd34d;border-radius:5px;padding:2px 7px;
  max-width:100%;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.br .go{font-weight:700;color:#b45309}
.br.plain{background:#f1f5f9;color:#475569;border-color:#e2e8f0;white-space:normal}
.br.clickable{cursor:pointer}
.br.clickable:hover{background:#fde68a;border-color:#f59e0b}
.warnbox{margin-top:12px;background:#fffbeb;border:1px solid #fcd34d;border-radius:10px;padding:12px 16px;font-size:13px}
.warnbox h3{margin:0 0 7px;font-size:13.5px;color:#92400e}
.warnbox ul{margin:0;padding-left:18px;line-height:1.7;color:#78350f}
.empty{padding:40px;text-align:center;color:var(--muted)}
.mini{margin-left:6px;border:1px solid var(--line);background:#fff;color:#334155;border-radius:6px;
  padding:3px 9px;font-size:11.5px;cursor:pointer}
.mini:hover{border-color:#2563eb;color:#2563eb}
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
  <p class="hint" id="hint">流程方向为从左到右；图较宽时用下方按钮一键看全。
    <button class="mini" id="fitBtn">适应宽度</button>
    <button class="mini" id="zoomBtn">实际大小</button>
  </p>
  <div class="swim-wrap" id="swimWrap"></div>
  <div class="warnbox" id="warnBox" style="display:none"></div>
</div>
<script>
var DATA = __DATA__;
var COL_W = 216, NODE_W = 196, ROW_H = 258, LABEL_W = 104, PAD_T = 16, ANCHOR = 96;
var COLORS = __COLORS__;

function esc(s){
  return String(s == null ? '' : s).replace(/[&<>"']/g, function(c){
    return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];
  });
}
function laneColor(i){ return COLORS[i % COLORS.length]; }

// 当前 flow 实际用到的泳道（裁掉没有任何节点的空泳道，避免大片空白）
function lanesForFlow(f, allLanes){
  var used = {};
  (f.nodes || []).forEach(function(n){ used[n.lane] = 1; });
  var out = allLanes.filter(function(l){ return used[l.name]; });
  return out.length ? out : allLanes.slice(0, 1);
}

// 泳道排序：起点角色钉在最上，其余泳道按「相邻节点尽量挨着」排列，
// 既符合从上往下的阅读习惯，又尽量减少跨行折返
function orderLanes(lanes, nodes){
  var names = lanes.map(function(l){ return l.name; });
  var n = names.length;
  if(n <= 1) return names;

  var firstLane = nodes.length ? nodes[0].lane : names[0];
  var head = names.indexOf(firstLane) >= 0 ? firstLane : names[0];
  var rest = names.filter(function(x){ return x !== head; });

  var pairs = [];
  for(var i = 0; i < nodes.length - 1; i++){
    var a = nodes[i].lane, b = nodes[i + 1].lane;
    if(a !== b && names.indexOf(a) >= 0 && names.indexOf(b) >= 0) pairs.push([a, b]);
  }
  if(!pairs.length) return [head].concat(rest);

  var best = rest.slice(), bestCost = Infinity;

  function evaluate(arr){
    var pos = {}; pos[head] = 0;
    for(var i = 0; i < arr.length; i++) pos[arr[i]] = i + 1;
    var cost = 0;
    for(var j = 0; j < pairs.length; j++) cost += Math.abs(pos[pairs[j][0]] - pos[pairs[j][1]]);
    return cost;
  }
  function perm(arr, k){
    if(k === arr.length){
      var c = evaluate(arr);
      if(c < bestCost){ bestCost = c; best = arr.slice(); }
      return;
    }
    for(var i = k; i < arr.length; i++){
      var t = arr[k]; arr[k] = arr[i]; arr[i] = t;
      perm(arr, k + 1);
      t = arr[k]; arr[k] = arr[i]; arr[i] = t;
    }
  }
  perm(rest.slice(), 0);
  return [head].concat(best);
}

// 图比容器宽时缩放到能看全，避免「第一眼只能看到前 8 个节点」
function applyZoom(fit){
  var wrap = document.getElementById('swimWrap');
  var swim = wrap.querySelector('.swim');
  if(!swim) return;
  var W = parseFloat(swim.style.width) || swim.offsetWidth;
  var H = parseFloat(swim.style.height) || swim.offsetHeight;
  if(fit){
    var avail = wrap.clientWidth || wrap.offsetWidth;
    var s = Math.min(1, avail / W);
    swim.style.transform = 'scale(' + s + ')';
    swim.style.transformOrigin = '0 0';
    wrap.style.height = Math.round(H * s + 2) + 'px';
    wrap.style.overflow = 'hidden';
  } else {
    swim.style.transform = '';
    wrap.style.height = '';
    wrap.style.overflow = 'auto';
  }
}
function autoFit(){ applyZoom(true); }

function renderFlow(idx){
  var flows = DATA.flows || [];
  var allLanes = DATA.lanes || [];
  if(!flows.length){ document.getElementById('swimWrap').innerHTML = '<div class="empty">没有解析到流程节点</div>'; return; }
  var f = flows[idx] || flows[0];
  var nodes = f.nodes || [];

  // 先裁空泳道，再按连线相邻度重排
  var keep = lanesForFlow(f, allLanes);
  var order = orderLanes(keep, nodes);
  var lanes = order.map(function(name){
    var hit = null;
    allLanes.forEach(function(l){ if(l.name === name) hit = l; });
    return hit || {name: name};
  });

  var li = {};
  lanes.forEach(function(l, i){ li[l.name] = i; });

  var H = Math.max(lanes.length * ROW_H + PAD_T * 2, 260);
  var bodyW = Math.max(nodes.length * COL_W + 40, 760);
  var W = LABEL_W + bodyW;
  document.getElementById('swimWrap').style.height = '';
  document.getElementById('swimWrap').style.overflow = 'auto';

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
    if(n.pre) h += '<div class="n-row pre"><span class="tag">前置</span><span title="' + esc(n.pre) + '">' + esc(n.pre) + '</span></div>';
    if(n.op)  h += '<div class="n-row op"><span class="tag">操作</span><span title="' + esc(n.op) + '">' + esc(n.op) + '</span></div>';
    if(n.res) h += '<div class="n-row res"><span class="tag">结果</span><span title="' + esc(n.res) + '">' + esc(n.res) + '</span></div>';
    if(t === 'decision'){
      if(n.branches && n.branches.length){
        h += '<div class="n-branches">';
        n.branches.forEach(function(b){
          var g = b.goto || '';
          h += '<span class="br' + (g ? ' clickable' : '') + '"' +
               (g ? ' data-goto="' + esc(g) + '" title="点击查看分支：' + esc(g) + '"' : '') + '>' +
               esc(b.label) + (g ? '<b class="go">↗</b>' : '') + '</span>';
        });
        h += '</div>';
      } else {
        h += '<div class="n-branches"><span class="br plain">判断节点 · 出口见相关分支</span></div>';
      }
    }
    h += '</div>';
  });

  h += '</div></div>';
  document.getElementById('swimWrap').innerHTML = h;

  // 判断节点的分支标签：点了直接跳到对应分支页签
  [].forEach.call(document.querySelectorAll('.br.clickable'), function(el){
    el.onclick = function(){
      var name = el.getAttribute('data-goto');
      var fi = -1;
      flows.forEach(function(x, k){ if(x.name === name) fi = k; });
      if(fi < 0) return;
      var tabs = document.getElementById('tabs');
      [].forEach.call(tabs.children, function(x, k){ x.classList.toggle('active', k === fi); });
      renderFlow(fi);
    };
  });

  autoFit();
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
  document.getElementById('fitBtn').onclick = function(){ applyZoom(true); };
  document.getElementById('zoomBtn').onclick = function(){ applyZoom(false); };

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
            branches = []
            if t == "decision":
                for b in (n.get("branches") or []):
                    if not isinstance(b, dict):
                        continue
                    bl = _clean_str(b.get("label"), 12)
                    bg = _clean_str(b.get("goto"), 30)
                    if bl:
                        branches.append({"label": bl, "goto": bg})
                    if len(branches) >= 2:
                        break
            nodes.append({
                "lane": lane,
                "title": _clean_str(n.get("title"), 28),
                "pre": _clean_str(n.get("pre"), 80),
                "op": _clean_str(n.get("op"), 80),
                "res": _clean_str(n.get("res"), 80),
                "type": t,
                "branches": branches,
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

    # 分支去向必须是真实存在的 flow；指向本 flow 等于「继续走主线」，只留条件文字
    flow_names = {f["name"] for f in flows}
    for f in flows:
        for n in f["nodes"]:
            for b in n.get("branches") or []:
                if b.get("goto") == f["name"] or b.get("goto") not in flow_names:
                    b["goto"] = ""

    warns = []
    for w in (data.get("warns") or []):
        s = _clean_str(w, 160)
        if s:
            warns.append(s)
        if len(warns) >= 8:
            break

    return {"title": title, "lanes": lanes, "flows": flows, "warns": warns}


def self_check(d: dict) -> list:
    """出图前的几何与完整性自检。返回中文问题列表，由调用方并入 warns。
    只报真正影响可读性的问题，最多 3 条，避免把图注刷成噪音。"""
    notes = []
    total = sum(len(f["nodes"]) for f in d["flows"])
    if total == 0:
        return ["没有解析到任何流程节点"]

    for f in d["flows"]:
        for i, n in enumerate(f["nodes"]):
            if n["type"] == "decision" and not n.get("branches"):
                notes.append(f"「{f['name']}」第 {i + 1} 步「{n['title']}」是判断节点，但没标出两个出口分别去哪")
                break

    longest = max(d["flows"], key=lambda f: len(f["nodes"]))
    if len(longest["nodes"]) > 14:
        notes.append(
            f"「{longest['name']}」共 {len(longest['nodes'])} 步，图会偏宽；"
            f"建议在 PRD 里把这一段拆成子流程，或人工拆成两张图"
        )

    used = {n["lane"] for f in d["flows"] for n in f["nodes"]}
    idle = [l["name"] for l in d["lanes"] if l["name"] not in used]
    if len(idle) >= 2:
        notes.append("这些泳道在流程里没有出现，已自动隐藏：" + "、".join(idle))

    return notes[:3]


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
