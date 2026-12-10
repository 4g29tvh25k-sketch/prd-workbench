#!/usr/bin/env node
/* nodes.json 契约 v0.1 校验器
 * 用法: node schema_validator.js <file.json>
 * 输出: { ok, errors[] }，退出码 0=通过 1=失败
 * 本逻辑与渲染器内嵌校验保持一致，修改需同步。
 */
const fs = require('fs');

const NODE_TYPES = ['normal', 'conditional', 'terminal'];

function validate(data) {
  const errors = [];
  const push = (e) => errors.push(e);

  if (!data || typeof data !== 'object') return { ok: false, errors: ['根节点必须是对象'] };
  if (data.schema !== 'prd-swimlane') push(`schema 必须为 prd-swimlane，实际: ${data.schema}`);
  if (data.version !== '0.1') push(`version 必须为 0.1，实际: ${data.version}`);
  if (data.error) return { ok: false, errors: [`理解层返回错误: ${data.error.code} ${data.error.message || ''}`] };

  if (!data.tabs || !Array.isArray(data.tabs) || data.tabs.length === 0) {
    push('tabs 必须为非空数组');
    return { ok: false, errors };
  }

  // lanes: 对象，key -> 数组
  if (!data.lanes || typeof data.lanes !== 'object') {
    push('lanes 必须为对象（laneGroup -> 泳道数组）');
    return { ok: false, errors };
  }
  const laneGroups = {};
  for (const g of Object.keys(data.lanes)) {
    const arr = data.lanes[g];
    if (!Array.isArray(arr) || arr.length === 0) { push(`laneGroup ${g} 必须为非空数组`); continue; }
    const ids = new Set();
    for (const l of arr) {
      if (!l.id || !l.name) push(`laneGroup ${g} 泳道缺 id/name`);
      if (l.id && ids.has(l.id)) push(`laneGroup ${g} 泳道 id 重复: ${l.id}`);
      if (l.id) ids.add(l.id);
    }
    laneGroups[g] = new Set(arr.map(l => l.id));
  }

  const tabIds = new Set();
  data.tabs.forEach((tab, ti) => {
    const tag = `tab[${ti}]`;
    if (!tab.id) push(`${tag} 缺 id`);
    else if (tabIds.has(tab.id)) push(`${tag} id 重复: ${tab.id}`);
    else tabIds.add(tab.id);
    if (!tab.name) push(`${tag} 缺 name`);
    if (typeof tab.summary !== 'string' || !tab.summary.trim()) push(`${tag} 缺 summary`);
    if (!tab.laneGroup || !laneGroups[tab.laneGroup]) push(`${tag} laneGroup 不存在: ${tab.laneGroup}`);
    if (!Array.isArray(tab.nodes) || tab.nodes.length === 0) { push(`${tag} nodes 必须为非空数组`); return; }

    const nodeIds = new Set();
    const laneSet = laneGroups[tab.laneGroup] || new Set();
    tab.nodes.forEach((n, ni) => {
      const ntag = `${tag}.node[${ni}]`;
      if (!n.id) push(`${ntag} 缺 id`);
      else if (nodeIds.has(n.id)) push(`${ntag} id 重复: ${n.id}`);
      else nodeIds.add(n.id);
      if (!n.lane) push(`${ntag} 缺 lane`);
      else if (!laneSet.has(n.lane)) push(`${ntag} lane "${n.lane}" 不在 laneGroup 泳道中`);
      if (!NODE_TYPES.includes(n.type)) push(`${ntag} type 非法: ${n.type}`);
      if (!n.title || !n.title.trim()) push(`${ntag} 缺 title`);
      if (typeof n.pre !== 'string' || !n.pre.trim()) push(`${ntag} 缺 pre（进入条件）`);
      if (typeof n.action !== 'string' || !n.action.trim()) push(`${ntag} 缺 action（操作）`);
      if (typeof n.result !== 'string' || !n.result.trim()) push(`${ntag} 缺 result（结果）`);
      if (n.loopTo !== undefined && n.loopTo !== null) {
        if (typeof n.loopTo !== 'string' || !nodeIds.has(n.loopTo)) {
          push(`${ntag} loopTo "${n.loopTo}" 必须是同 tab 内已出现的节点 id`);
        }
        if (n.loopTo === n.id) push(`${ntag} loopTo 禁止自环`);
      }
    });

    // warnings / questions 结构
    if (tab.warnings !== undefined && !Array.isArray(tab.warnings)) push(`${tag} warnings 必须为数组`);
    if (tab.questions !== undefined && !Array.isArray(tab.questions)) push(`${tag} questions 必须为数组`);
    else if (Array.isArray(tab.questions)) {
      tab.questions.forEach((q, qi) => {
        if (!q || typeof q.q !== 'string' || !q.q.trim()) push(`${tag}.questions[${qi}] 缺 q`);
      });
    }
  });

  // meta 弱校验
  if (data.meta !== undefined) {
    if (typeof data.meta !== 'object') push('meta 必须为对象');
    else {
      if (data.meta.sources && typeof data.meta.sources !== 'object') push('meta.sources 必须为对象');
      if (data.meta.engine && typeof data.meta.engine !== 'object') push('meta.engine 必须为对象');
    }
  }

  return { ok: errors.length === 0, errors };
}

/* 渲染器内嵌版（字符串形式，供 HTML 复用） */
const VALIDATOR_JS = `function validateSwimlane(data) {
  const errors = [];
  const NODE_TYPES = ['normal', 'conditional', 'terminal'];
  if (!data || typeof data !== 'object') return { ok: false, errors: ['根节点必须是对象'] };
  if (data.schema !== 'prd-swimlane') errors.push('schema 必须为 prd-swimlane');
  if (data.version !== '0.1') errors.push('version 必须为 0.1');
  if (data.error) return { ok: false, errors: ['理解层返回错误: ' + (data.error.code||'') + ' ' + (data.error.message||'')] };
  if (!data.tabs || !Array.isArray(data.tabs) || data.tabs.length === 0) {
    errors.push('tabs 必须为非空数组'); return { ok: false, errors };
  }
  if (!data.lanes || typeof data.lanes !== 'object') {
    errors.push('lanes 必须为对象'); return { ok: false, errors };
  }
  const laneGroups = {};
  for (const g of Object.keys(data.lanes)) {
    const arr = data.lanes[g];
    if (!Array.isArray(arr) || arr.length === 0) { errors.push('laneGroup ' + g + ' 必须为非空数组'); continue; }
    const ids = new Set();
    for (const l of arr) {
      if (!l.id || !l.name) errors.push('laneGroup ' + g + ' 泳道缺 id/name');
      if (l.id && ids.has(l.id)) errors.push('laneGroup ' + g + ' 泳道 id 重复: ' + l.id);
      if (l.id) ids.add(l.id);
    }
    laneGroups[g] = new Set(arr.map(l => l.id));
  }
  const tabIds = new Set();
  data.tabs.forEach((tab, ti) => {
    const tag = 'tab[' + ti + ']';
    if (!tab.id) errors.push(tag + ' 缺 id');
    else if (tabIds.has(tab.id)) errors.push(tag + ' id 重复: ' + tab.id);
    else tabIds.add(tab.id);
    if (!tab.name) errors.push(tag + ' 缺 name');
    if (typeof tab.summary !== 'string' || !tab.summary.trim()) errors.push(tag + ' 缺 summary');
    if (!tab.laneGroup || !laneGroups[tab.laneGroup]) errors.push(tag + ' laneGroup 不存在: ' + tab.laneGroup);
    if (!Array.isArray(tab.nodes) || tab.nodes.length === 0) { errors.push(tag + ' nodes 必须为非空数组'); return; }
    const nodeIds = new Set();
    const laneSet = laneGroups[tab.laneGroup] || new Set();
    tab.nodes.forEach((n, ni) => {
      const ntag = tag + '.node[' + ni + ']';
      if (!n.id) errors.push(ntag + ' 缺 id');
      else if (nodeIds.has(n.id)) errors.push(ntag + ' id 重复: ' + n.id);
      else nodeIds.add(n.id);
      if (!n.lane) errors.push(ntag + ' 缺 lane');
      else if (!laneSet.has(n.lane)) errors.push(ntag + ' lane "' + n.lane + '" 不在 laneGroup 泳道中');
      if (!NODE_TYPES.includes(n.type)) errors.push(ntag + ' type 非法: ' + n.type);
      if (!n.title || !n.title.trim()) errors.push(ntag + ' 缺 title');
      if (typeof n.pre !== 'string' || !n.pre.trim()) errors.push(ntag + ' 缺 pre');
      if (typeof n.action !== 'string' || !n.action.trim()) errors.push(ntag + ' 缺 action');
      if (typeof n.result !== 'string' || !n.result.trim()) errors.push(ntag + ' 缺 result');
      if (n.loopTo !== undefined && n.loopTo !== null) {
        if (typeof n.loopTo !== 'string' || !nodeIds.has(n.loopTo)) errors.push(ntag + ' loopTo "' + n.loopTo + '" 必须是同 tab 内已出现的节点 id');
        if (n.loopTo === n.id) errors.push(ntag + ' loopTo 禁止自环');
      }
    });
    if (tab.warnings !== undefined && !Array.isArray(tab.warnings)) errors.push(tag + ' warnings 必须为数组');
    if (tab.questions !== undefined && !Array.isArray(tab.questions)) errors.push(tag + ' questions 必须为数组');
  });
  return { ok: errors.length === 0, errors };
}`;

if (require.main === module) {
  const file = process.argv[2];
  if (!file) { console.error('用法: node schema_validator.js <file.json>'); process.exit(2); }
  let data;
  try { data = JSON.parse(fs.readFileSync(file, 'utf8')); }
  catch (e) { console.error('JSON 解析失败: ' + e.message); process.exit(1); }
  const r = validate(data);
  console.log(JSON.stringify(r, null, 2));
  process.exit(r.ok ? 0 : 1);
}

module.exports = { validate, VALIDATOR_JS };
