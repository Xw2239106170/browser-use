# 启动 demo.py

确保 Ollama 已在运行，且 `ollama list` 能看到 `qwen3:8b`。如果模型尚未安装，运行 `ollama pull qwen3:8b`。脚本使用本机的 `http://127.0.0.1:11434/v1`。

在仓库根目录执行以下命令，然后输入任务。默认会启动已安装的 Chrome、Chromium 或 Edge，并使用临时浏览器配置。

```powershell
uv run python demo.py
```

结果显示后，浏览器窗口会保留，方便查看页面。查看完毕后，在终端按 Enter 结束程序并清理脚本启动的浏览器。如果通过管道输入任务，标准输入结束时程序会直接退出。

如需连接已经启用远程调试的浏览器，先确认其 `/json/version` 能访问，再在同一个 PowerShell 窗口设置 CDP 地址。

```powershell
$env:DEMO_CDP_URL = 'http://127.0.0.1:9222'
uv run python demo.py
```

运行 `Remove-Item Env:DEMO_CDP_URL` 可恢复默认启动方式。
