# 换成你自己的模型 API

这套工具不带任何模型额度，推理走**你自己的 key**。只要是 OpenAI 兼容协议，换厂商只改三个环境变量，代码不用动。

## 一、三个变量

```bash
LLM_BASE_URL=https://api.deepseek.com     # 服务地址
LLM_API_KEY=sk-你自己的key                 # 你的密钥，只在服务端
LLM_MODEL=deepseek-chat                   # 模型名
```

改完重启进程即可，页面右上角 `/api/health` 会显示当前实际在用的模型名。

**base_url 怎么填都行**，下面四种写法等价，程序会自动归一：

| 你填的 | 实际请求 |
|---|---|
| `https://api.deepseek.com` | `https://api.deepseek.com/v1/chat/completions` |
| `https://api.deepseek.com/v1` | 同上 |
| `https://open.bigmodel.cn/api/paas/v4` | `.../v4/chat/completions` |
| `https://x.com/v1/chat/completions` | 原样使用 |

## 二、常见厂商填法

模型名会随厂商更新，**以下只作形状参考，以各家文档为准**。

| 厂商 | `LLM_BASE_URL` | `LLM_MODEL` 示例 |
|---|---|---|
| DeepSeek | `https://api.deepseek.com` | `deepseek-chat` |
| OpenAI | `https://api.openai.com` | `gpt-4o-mini` |
| 阿里云百炼（通义） | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` |
| 智谱 GLM | `https://open.bigmodel.cn/api/paas/v4` | `glm-4-plus` |
| 月之暗面 Kimi | `https://api.moonshot.cn/v1` | `moonshot-v1-32k` |
| 本地 Ollama | `http://127.0.0.1:11434/v1` | `qwen2.5:14b` |
| 本地 vLLM | `http://127.0.0.1:8000/v1` | 你部署的模型名 |
| LM Studio | `http://127.0.0.1:1234/v1` | 加载的模型名 |

本地跑就把 `LLM_API_KEY` 随便填个非空字符串，多数本地服务不校验。

## 三、读图要单独配一个模型

泳道图支持把 PRD 里的画板截图一起送给**多模态模型**。这一步默认关闭，开了才走图：

```bash
LLM_VISION_MODEL=qwen-vl-max      # 或 gpt-4o、glm-4v-plus 等支持图片的模型
```

不配这一项时，泳道图只按文字生成，产物里会标注"未读图"——不会假装看过图。

## 四、四个坑，已经替你踩过

1. **厂商不认 `response_format` / `reasoning_effort`**：这两个是 OpenAI 侧的字段，部分实现会直接 400。程序第一次失败后会**自动去掉这两个字段重试一次**，实测可用。
2. **`max_tokens` 超上限**：默认 16000，小模型如果报超限，把请求里的值调小（`call_llm` 的 `max_tokens` 参数）。
3. **推理型模型拒绝 `temperature`**：这类模型通常只接受默认温度，遇到 400 时删掉该字段或换模型。
4. **JSON 不走 `json_object` 也能用**：即使厂商不支持 JSON 模式，提示词里已经硬性要求纯 JSON，解析层也能从带代码块或带解释的返回里抠出对象。

## 五、自检

```bash
curl -s http://127.0.0.1:3000/api/health
# {"ok":true,"model":"你配置的模型名"}
```

再跑一次生成，页面顶部会显示本次调用消耗的 token 数。费用走你自己的账号，与作者无关。

## 六、换模型会影响什么

- **用例质量**：取决于模型对长文档的遵循能力，建议上下文窗口 ≥ 32K。
- **泳道图质量**：先定 `nodes.json` 契约再渲染，换模型不会把结构搞变形，最多个别节点命名不准。
- **速度**：推理档位（`LLM_REASONING_EFFORT`）调低会快很多，代价是复杂 PRD 的判断力下降。
