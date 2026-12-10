# PRD 工作台：用例生成 + 流程泳道图

把一份 PRD 变成两样可以直接交付的东西：

- **功能测试用例**：按固定规范生成 XMind（同时出新版 `content.json` 与 XMind 8 兼容的旧版 `content.xml`）
- **流程泳道图**：按角色分泳道、按分支分页，输出**自包含 HTML**，离线能开、能直接发给别人看

服务端是**单文件纯标准库实现**（无 Flask、无第三方包），一个进程、一个 SQLite、一个静态页就能跑起来。

---

## 一、它解决什么问题

PRD 转用例这件事，难的不是"让模型写几条"，而是三件容易被跳过的事：

1. **格式必须能落地**：产物要能直接导入团队在用的 XMind，而不是一段 Markdown 让人手工搬。
2. **废弃需求不能混进来**：PRD 里被删除线划掉的内容是已废弃需求，一旦生成用例就是错的需求。本工具对 `.docx` 精确解析 `w:strike` / `w:dstrike`，粘贴路径由前端打标记，判不了的输入会**显式标注"未验证删除线"**，不静默当作正常需求。
3. **图和正文冲突时不许自己选**：PRD 正文说一套、内嵌流程图说另一套，是最常见的坑。此时工具**不自动取舍**，把冲突标注出来交回给人。

## 二、两块能力

| 能力 | 输入 | 输出 |
|---|---|---|
| 用例生成 | PRD 文本 / `.docx` / 粘贴（带删除线标记） | `.xmind`（新旧两版格式）、页面预览 |
| 泳道图 | PRD 文本 / 内嵌流程图读图结果 | 自包含 HTML、`nodes.json`（可复核的契约数据） |

两块能力共享同一套输入适配层：文档来源与能力解耦，换来源不用改下游。

## 三、快速开始

```bash
# 1. 生成登录口令与哈希
python3 setup.py            # 交互式输入口令，打印 CG_PASSWORD_HASH

# 2. 配置环境变量（复制 .env.example 后填）
export LLM_API_KEY=你的模型key
export LLM_BASE_URL=https://api.deepseek.com
export LLM_MODEL=deepseek-chat
export CG_USER=admin
export CG_PASSWORD_HASH='pbkdf2$220000$...'

# 3. 启动
python3 app.py              # 默认 127.0.0.1:3000
```

浏览器打开 `http://127.0.0.1:3000`。模型侧只要求**兼容 OpenAI 协议**，换 Qwen / GLM / 本地 vLLM 都行，改 `LLM_BASE_URL` 即可。

## 四、配置项

| 变量 | 默认 | 说明 |
|---|---|---|
| `LLM_API_KEY` | 空 | 模型密钥，只在服务端使用，不下发前端 |
| `LLM_BASE_URL` | `https://api.deepseek.com` | 任何 OpenAI 兼容端点 |
| `LLM_MODEL` | `deepseek-chat` | 模型名 |
| `LLM_REASONING_EFFORT` | `max` | 推理档位，非推理模型可忽略 |
| `CG_USER` / `CG_PASSWORD_HASH` | `tester` / 空 | 单账号登录；哈希为空则网页登录不可用 |
| `CG_BIND` / `CG_PORT` | `127.0.0.1` / `3000` | **默认只听本机**，对外暴露请自行加反代与 HTTPS |
| `CG_DEMO_USER` / `CG_DEMO_DAILY_RUNS` | `demo` / `3` | 可选的访客账号，独立口令与每日配额 |

## 五、设计取舍

- **零第三方依赖**：部署环境不需要 pip、不需要虚拟环境，拷贝即跑。代价是 HTTP 层、模板、鉴权都要自己写。
- **产物有保留期**：默认 12 小时自动清理，避免磁盘被历史产物堆满。
- **单账号 + 口令哈希**：PBKDF2-SHA256 22 万轮，失败次数锁定，适合个人或小团队自用；不是多租户系统。
- **契约先行**：泳道图先定 `nodes.json` 的 schema，前端只渲染契约，模型换了产物不变形；`lib/schema_validator.js` 可离线校验。

## 六、数据与合规

- 本仓库**不含任何真实项目、客户或公司资料**。`demo/` 下的示例（门店设备报修与维修结算）是为演示虚构的业务场景，人名、组织、单号均为编造。
- 仓库自带脱敏扫描器，提交前自查：

```bash
python3 tools/scan_sensitive.py --strict
```

扫描范围：密钥特征、手机号、邮箱、身份证、银行卡、内网 IP、私有路径、以及 `denylist.txt` 里的自定义词（项目名、客户名等）。`denylist.txt` 已被 `.gitignore` 忽略，只在本地存在，不会把敏感词本身带进提交。

## 七、目录结构

```
app.py                  # 服务端：路由、鉴权、用例生成、产物管理
swimlane.py             # 泳道图：PRD → nodes.json 契约
static/index.html       # 前端单页（规范展示 + 输入 + 结果）
extension/              # 可选：浏览器插件，一键抓文档正文与画板截图
lib/schema_validator.js # nodes.json 契约校验器
docs/                   # 理解层提示词模板
demo/                   # 虚构示例：PRD、泳道图、能力演示页
tools/scan_sensitive.py # 提交前脱敏扫描
setup.py                # 生成口令哈希
```

## 八、License

MIT，见 `LICENSE`。
