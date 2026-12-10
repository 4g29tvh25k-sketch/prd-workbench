# 泳道图数据契约 v0.2（flows 结构）

> 状态：v0.2（2026-12-10）
> 适用：`swimlane.py` 的 `normalize()` 输出、`lib/schema_validator.js` 的校验对象、前端 `DATA` 变量
> 关系：v0.1（`tabs` + `lanes` 对象 + `normal/conditional/terminal`）已废弃，见 `prompt-template-v0.1.md` 顶部注记

## 一、为什么有 v0.2

v0.1 是早期设计稿，代码实现走的是另一套形状，两边从未对齐：校验器认 `tabs`，生成器输出 `flows`；校验器认 `normal/conditional/terminal`，生成器输出 `start/process/decision/end`。结果是**校验器永远校验不了真实产物**，形同虚设。

v0.2 以实际在跑的代码为准，把文档、校验器、渲染器三者统一到同一套字段。

## 二、数据形状

```json
{
  "title": "流程标题",
  "lanes": [
    { "name": "客户" },
    { "name": "系统" }
  ],
  "flows": [
    {
      "name": "主流程",
      "nodes": [
        {
          "lane": "客户",
          "title": "提交预约",
          "pre": "已登录并选择房型",
          "op": "填写日期并提交",
          "res": "预约单生成",
          "type": "start",
          "branches": []
        }
      ]
    }
  ],
  "warns": ["原文矛盾或缺口，需人工确认"]
}
```

## 三、字段约束

| 字段 | 类型 | 约束 |
|---|---|---|
| `title` | string | 1-60 字，非空 |
| `lanes[].name` | string | 1-24 字，全局唯一 |
| `lanes` | array | 1-8 条 |
| `flows[].name` | string | 1-30 字，全局唯一，`branches.goto` 靠它寻址 |
| `flows` | array | 1-8 条 |
| `nodes` | array | 2-24 个；首个 `type=start`，末个 `type=end` |
| `nodes[].lane` | string | 必须存在于 `lanes` |
| `nodes[].title` | string | 1-28 字 |
| `nodes[].pre/op/res` | string | 各 ≤80 字，超出前端截断为 2 行 |
| `nodes[].type` | enum | `start` / `process` / `decision` / `end` |
| `nodes[].branches` | array | 最多 2 个，仅 `decision` 有效 |
| `branches[].label` | string | 1-12 字，出口条件 |
| `branches[].goto` | string | 目标 flow 名；留空表示「继续走本流程主线」 |
| `warns` | array | ≤8 条，字符串 |

## 四、渲染侧的约定（不在数据里，由渲染器决定）

1. **空泳道不进图**：某个 flow 没用到某条泳道，渲染该 flow 时直接不画，避免大片空白。
2. **泳道自动排序**：起点角色（`nodes[0].lane`）固定在最上，其余泳道按「相邻节点跨泳道次数 × 距离」最小化排列，减少折返。
3. **首尾类型兜底**：即使模型写错，`normalize` 也会把首节点改成 `start`、末节点改成 `end`。
4. **未知泳道收敛**：模型写了 `lanes` 里没有的角色，落到第一条泳道，不整张图报废。
5. **分支自指不显示箭头**：`goto` 等于当前 flow 名时视为「继续主线」，只显示条件文字。
6. **超宽自动缩放**：图宽超过容器时自动缩放到可视宽度，另有「适应宽度 / 实际大小」按钮。

## 五、怎么校验

```bash
node lib/schema_validator.js nodes.json
```

输出 `{ ok, errors[], warnings[] }`，退出码 0 通过 / 1 失败。

`errors` 是硬错误（结构不合法），`warnings` 是可跑但有隐患的点（如 `goto` 指向不存在的 flow、`pre/op/res` 超长、有 decision 但没标分支）。

## 六、改动规则

- 改 `normalize()` 的输出字段，必须同步改本文件序号与 `schema_validator.js`，并在提交信息里写明「契约变更」。
- 只改渲染样式（颜色、间距、泳道顺序算法）不算契约变更，不必升版本。
