#!/usr/bin/env node
/* flows 契约 v0.2 校验器（与 swimlane.py 的 normalize 输出保持一致）
 * 用法: node schema_validator.js <file.json>
 * 输出: { ok, errors[], warnings[] }，退出码 0=通过 1=失败
 *
 * v0.1（tabs + lanes 对象 + normal/conditional/terminal 节点类型）已废弃，
 * 历史说明见 docs/prompt-template-v0.1.md 顶部注记。
 */
const fs = require('fs');

const NODE_TYPES = ['start', 'process', 'decision', 'end'];
const MAX_LANES = 8;
const MAX_FLOWS = 8;
const MAX_NODES = 24;
const MAX_WARNS = 8;

function isStr(v, max) {
  return typeof v === 'string' && v.trim().length > 0 && v.length <= max;
}

function validate(data) {
  const errors = [];
  const warnings = [];
  const push = (e) => errors.push(e);
  const warn = (w) => warnings.push(w);

  if (!data || typeof data !== 'object' || Array.isArray(data)) {
    return { ok: false, errors: ['根节点必须是对象'], warnings };
  }

  if (!isStr(data.title, 60)) push('title 必须为 1-60 字的非空字符串');

  // ---- lanes
  if (!Array.isArray(data.lanes) || data.lanes.length === 0) {
    push('lanes 必须为非空数组');
    return { ok: false, errors, warnings };
  }
  if (data.lanes.length > MAX_LANES) push(`lanes 最多 ${MAX_LANES} 条，实际 ${data.lanes.length}`);
  const laneNames = new Set();
  data.lanes.forEach((l, i) => {
    const tag = `lanes[${i}]`;
    if (!l || typeof l !== 'object') { push(`${tag} 必须是对象`); return; }
    if (!isStr(l.name, 24)) { push(`${tag}.name 必须为 1-24 字`); return; }
    if (laneNames.has(l.name)) push(`${tag}.name 重复：${l.name}`);
    laneNames.add(l.name);
  });

  // ---- flows
  if (!Array.isArray(data.flows) || data.flows.length === 0) {
    push('flows 必须为非空数组');
    return { ok: false, errors, warnings };
  }
  if (data.flows.length > MAX_FLOWS) push(`flows 最多 ${MAX_FLOWS} 条，实际 ${data.flows.length}`);

  // 先收集全部 flow 名，branches.goto 才能跨 flow 校验
  const flowNames = new Set();
  data.flows.forEach((f) => {
    if (f && typeof f === 'object' && isStr(f.name, 30)) flowNames.add(f.name);
  });
  const flowNameList = data.flows
    .filter((f) => f && typeof f === 'object' && isStr(f.name, 30))
    .map((f) => f.name);
  if (new Set(flowNameList).size !== flowNameList.length) push('flows.name 存在重复');

  data.flows.forEach((f, fi) => {
    const tag = `flows[${fi}]`;
    if (!f || typeof f !== 'object') { push(`${tag} 必须是对象`); return; }
    if (!isStr(f.name, 30)) push(`${tag}.name 必须为 1-30 字`);
    if (!Array.isArray(f.nodes)) { push(`${tag}.nodes 必须是数组`); return; }
    const n = f.nodes.length;
    if (n < 2) push(`${tag}.nodes 至少 2 个节点，实际 ${n}`);
    if (n > MAX_NODES) push(`${tag}.nodes 最多 ${MAX_NODES} 个，实际 ${n}`);

    f.nodes.forEach((node, ni) => {
      const nt = `${tag}.nodes[${ni}]`;
      if (!node || typeof node !== 'object') { push(`${nt} 必须是对象`); return; }
      if (!isStr(node.lane, 24)) push(`${nt}.lane 必须为 1-24 字`);
      else if (!laneNames.has(node.lane)) push(`${nt}.lane 不在 lanes 里：${node.lane}`);
      if (!isStr(node.title, 28)) push(`${nt}.title 必须为 1-28 字`);
      if (!NODE_TYPES.includes(node.type)) {
        push(`${nt}.type 必须为 ${NODE_TYPES.join('/')}，实际 ${node.type}`);
      }
      ['pre', 'op', 'res'].forEach((k) => {
        if (node[k] != null && typeof node[k] !== 'string') push(`${nt}.${k} 必须是字符串`);
        else if (typeof node[k] === 'string' && node[k].length > 80) warn(`${nt}.${k} 超过 80 字，展示会被截断`);
      });
      if (node.branches != null) {
        if (!Array.isArray(node.branches)) push(`${nt}.branches 必须是数组`);
        else if (node.branches.length) {
          if (node.type !== 'decision') warn(`${nt} 不是 decision，branches 会被忽略`);
          if (node.branches.length > 2) push(`${nt}.branches 最多 2 个出口`);
          node.branches.forEach((b, bi) => {
            const bt = `${nt}.branches[${bi}]`;
            if (!b || typeof b !== 'object') { push(`${bt} 必须是对象`); return; }
            if (!isStr(b.label, 12)) push(`${bt}.label 必须为 1-12 字`);
            if (b.goto) {
              if (!isStr(b.goto, 30)) push(`${bt}.goto 必须为 1-30 字或留空`);
              else if (!flowNames.has(b.goto)) warn(`${bt}.goto 指向不存在的 flow：${b.goto}`);
            }
          });
        }
      }
    });

    if (f.nodes.length) {
      if (f.nodes[0] && f.nodes[0].type !== 'start') push(`${tag} 首个节点 type 必须为 start`);
      const last = f.nodes[f.nodes.length - 1];
      if (last && last.type !== 'end') push(`${tag} 末个节点 type 必须为 end`);
    }
  });

  // ---- warns
  if (data.warns != null) {
    if (!Array.isArray(data.warns)) push('warns 必须是数组');
    else {
      if (data.warns.length > MAX_WARNS) warn(`warns 建议不超过 ${MAX_WARNS} 条，实际 ${data.warns.length}`);
      data.warns.forEach((w, i) => {
        if (typeof w !== 'string') push(`warns[${i}] 必须是字符串`);
      });
    }
  }

  // ---- 一致性：有 decision 但全无 branches，视为理解层漏输出
  const decisions = [];
  data.flows.forEach((f) => (f.nodes || []).forEach((n) => {
    if (n && n.type === 'decision') decisions.push(n);
  }));
  if (decisions.length && decisions.every((n) => !n.branches || !n.branches.length)) {
    warn(`${decisions.length} 个 decision 节点都没有 branches，分支去向未标注`);
  }

  return { ok: errors.length === 0, errors, warnings };
}

if (require.main === module) {
  const file = process.argv[2];
  if (!file) { console.error('用法: node schema_validator.js <file.json>'); process.exit(2); }
  let data;
  try {
    data = JSON.parse(fs.readFileSync(file, 'utf8'));
  } catch (e) {
    console.error('JSON 解析失败: ' + e.message);
    process.exit(1);
  }
  const r = validate(data);
  console.log(JSON.stringify(r, null, 2));
  process.exit(r.ok ? 0 : 1);
}

module.exports = { validate, NODE_TYPES, MAX_LANES, MAX_FLOWS, MAX_NODES };
