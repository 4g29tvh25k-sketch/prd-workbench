# PRD 工作台 · 执行代码包

**中文** | [English](README.en.md)

一份 PRD 进来，两样交付物出去：**可导入 XMind 的功能测试用例**，和**自包含的流程泳道图 HTML**。

本包除 `demo/` 下一份虚构示例外，**不含任何真实业务数据**：没有客户的 PRD、没有历史产物。输入由使用者自备。

> **语言说明**：程序本身、提示词、以及全部产物（用例、泳道图节点）目前都是**中文**。英文版 README 只解决"看得懂这是什么"，让非中文读者能理解用途和跑法；英文提示词模板与英文输出模式在计划中，尚未提供，请勿预期英文产物。

## 在线看效果

不想装环境，可以先打开在线演示：<https://pwm0npxqdo.doubao.link/app/app_17kq4242z3t>

里面是一份虚构 PRD 跑出来的真实产物，不是设计稿：泳道图可以切分支页签、点判断节点跳转，用例可以展开看前置/步骤/预期。

## 先看产出

下面两张是**真实渲染结果**，不是设计稿：输入一份虚构的《宠物寄养预约》PRD（[`demo/pet-boarding-prd.md`](demo/pet-boarding-prd.md)），由程序直接生成。

![泳道图全景](demo/pet-boarding-swimlane.svg)

全景图较宽，点开可以放大看完整 12 步；下面是同一张图的细节裁切。

![泳道图细节](demo/overview.svg)

图里那几条黄色提示，对应 PRD 里自相矛盾的地方（定金比例、尾款时点、超期单价缺失）。程序不替使用者拍板，只把冲突列成待确认事项，用例那边同样会另出一份 `-issues.md`。

## 一、链路

```
读文档  →  读图  →  生成用例  →  生成泳道图  →  产物
```

| 环节 | 落地方式 |
|---|---|
| 读文档 | `.docx` 走 OOXML 精确解析，`w:strike` / `w:dstrike` 标为废弃内容；`.txt` / `.md` / 粘贴文本走前端标记；判不了的输入显式标注"未验证删除线" |
| 读图 | 配置 `LLM_VISION_MODEL` 后，画板截图随泳道图请求一起送多模态模型，作为骨架的第一来源；不配则跳过并在产物里标注"未读图" |
| 生成用例 | 单次调用同时产出 XMind 2020+ 原生格式（`content.json`）与 XMind 8 兼容格式（`content.xml`）；结构固定为 模块 → 子模块 → 单条用例 → 前置条件/步骤/预期结果。**PRD 自相矛盾或逻辑硬缺口不进用例正文，另出一份「待确认事项」清单**（页面黄框 + `-issues.md`） |
| 生成泳道图 | 先产出 `nodes.json` 契约，再由前端渲染为自包含 HTML；多分支自动分页签，离线可开 |
| 产物管理 | 保留期默认 12 小时自动清理；单账号口令登录；浏览器插件可走令牌桥接通道 |

## 二、快速开始

```bash
python3 setup.py            # 设置口令，生成 CG_PASSWORD_HASH 写入 .env
cp .env.example .env        # 填 LLM_API_KEY / LLM_BASE_URL / LLM_MODEL
set -a && . ./.env && set +a
python3 app.py              # 默认 127.0.0.1:3000
```

浏览器打开 `http://127.0.0.1:3000`。模型侧只要求兼容 OpenAI 协议，换厂商、换本地 vLLM/Ollama 都只改环境变量。

**换自己的模型 API 看 [`docs/byo-model.md`](docs/byo-model.md)**：各厂商填法、base_url 归一规则、四个常见报错的处理方式。

## 三、配置

| 变量 | 默认 | 说明 |
|---|---|---|
| `LLM_API_KEY` | 空 | 只在服务端使用，不下发前端 |
| `LLM_BASE_URL` | `https://api.deepseek.com` | 任何 OpenAI 兼容端点 |
| `LLM_MODEL` | `deepseek-chat` | 文本模型名 |
| `LLM_VISION_MODEL` | 空 | 多模态模型名；留空则泳道图不读图 |
| `LLM_REASONING_EFFORT` | `max` | 推理档位，非推理模型可忽略 |
| `CG_USER` / `CG_PASSWORD_HASH` | `admin` / 空 | 单账号；哈希为空则网页登录不可用 |
| `CG_BIND` / `CG_PORT` | `127.0.0.1` / `3000` | 默认只听本机 |
| `CG_DEMO_USER` / `CG_DEMO_DAILY_RUNS` | `demo` / `3` | 可选访客账号，独立口令与配额 |

## 四、目录

```
app.py                  # 服务端：路由、鉴权、文档解析、用例生成、产物与清理
swimlane.py             # 泳道图：PRD → flows 结构 → 自包含 HTML（含布局与自检）
static/index.html       # 前端单页
extension/              # 可选：飞书专用浏览器插件，抓正文与画板截图；不装也能用
lib/schema_validator.js # flows 契约 v0.2 校验（node lib/schema_validator.js <file.json>）
docs/swimlane-contract-v0.2.md  # 现行泳道图数据契约
docs/prompt-template-v0.1.md    # 早期设计留档，已废弃，勿作实现依据
tests/smoke.py          # 离线回归测试，不联网不调模型
setup.py                # 口令哈希生成
tools/scan_sensitive.py # 提交前脱敏扫描（开发自用）
```

改完代码先跑这两条，都不用联网：

```bash
python3 tests/smoke.py                 # 结构不变量：规范化、渲染、自检、XMind 双格式
node lib/schema_validator.js 产物.json  # 契约校验，errors 硬错误 / warnings 隐患
```

## 五、设计取舍

- **零第三方依赖**：只用 Python 标准库，拷贝即跑，不依赖 pip 和虚拟环境。代价是 HTTP 层、鉴权、XML 生成全部手写。
- **删除线是硬约束**：废弃需求如果被生成成用例，后面所有评审都建立在错的需求上。判不了就标注，不静默放行。
- **冲突不静默**：泳道图把缺失与矛盾写进 `warns`；用例把 PRD 内部矛盾写进 `issues`，按更保守的说法生成，两种原文都列出来让人裁决。工具不替产品做决定，也不挑一种沉默生成。
- **契约先行**：泳道图先定 schema 再渲染，模型换了产物不变形。

## 六、边界

- 本包不含示例业务数据；首次使用请自备一份可公开的 PRD 做冒烟。
- 单账号口令登录，不是多租户系统；对外暴露请自行加反向代理与 HTTPS。
- `tools/scan_sensitive.py` 用于提交前自查，`denylist.txt` 已被忽略，只在本地存在。

## 七、跑在哪、用谁的模型

**跑在本机。** 默认只监听 `127.0.0.1:3000`，产物（`.xmind`、`.html`）通过浏览器直接下载到本地。不提供任何线上地址，也不依赖任何云厂商。需要远程访问，自己准备机器并加反向代理与 HTTPS——那是使用者自己的选择。

**模型自己接。** 工具不带任何额度。填自己的 `LLM_API_KEY` 接厂商 API，或把 `LLM_BASE_URL` 指向你自己的 agent / 网关（只要暴露 OpenAI 兼容的 `/chat/completions`，本地 vLLM、Ollama、自建服务都行）。

**输入不限来源。** 飞书、语雀、Confluence、本地 Word 导出的 `.docx` 最稳（删除线逐字精确），也可以直接粘贴正文。附带的浏览器插件只针对飞书，属于可选项。

## 八、License

MIT，见 `LICENSE`。
