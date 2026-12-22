# 启动 demo.py

默认配置使用 Ollama。确保 Ollama 已在运行，且 `ollama list` 能看到 `qwen3:8b`。如果模型尚未安装，运行 `ollama pull qwen3:8b`。脚本使用本机的 `http://127.0.0.1:11434/v1`。

也可以在 `my-agent/configs/website.toml` 的 `[llm]` 中选择 `openai`、`deepseek`、`anthropic`、`google`、`openrouter` 或 `openai-compatible`。远程供应商的 API Key 通过 `api_key_env` 指向环境变量。

在仓库根目录执行以下命令，然后输入任务。默认会启动已安装的 Chrome、Chromium 或 Edge，并使用临时浏览器配置。

```powershell
uv run python demo.py
```

交互 demo 使用 `DEMO_*` 环境变量选择供应商。下面的命令使用 DeepSeek

```powershell
$env:DEMO_PROVIDER = 'deepseek'
$env:DEMO_MODEL = 'deepseek-chat'
$env:DEMO_API_KEY_ENV = 'DEEPSEEK_API_KEY'
$env:DEEPSEEK_API_KEY = '在此设置密钥'
uv run python demo.py
```

结果显示后，浏览器窗口会保留，方便查看页面。查看完毕后，在终端按 Enter 结束程序并清理脚本启动的浏览器。如果通过管道输入任务，标准输入结束时程序会直接退出。

如需连接已经启用远程调试的浏览器，先确认其 `/json/version` 能访问，再在同一个 PowerShell 窗口设置 CDP 地址。

```powershell
$env:DEMO_CDP_URL = 'http://127.0.0.1:9222'
uv run python demo.py
```

运行 `Remove-Item Env:DEMO_CDP_URL` 可恢复默认启动方式。
