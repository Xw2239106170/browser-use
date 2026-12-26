# Web Agent 网页感知与执行实验

每轮使用独立的临时 Chromium 配置。所有命令均从仓库根目录执行。

## 在指定网站执行任务

编辑 [configs/website.toml](configs/website.toml)。将 `[website]` 下的 `url` 改为完整的 HTTP(S) 起始网址，`task` 改为任务描述。`[llm]` 中的 `provider` 选择供应商，`model` 填写供应商支持的模型名。中文输入选 `executor = "cdp"`。

支持的供应商包括 `ollama`、`openai`、`deepseek`、`anthropic`、`google`、`openrouter` 和 `openai-compatible`。模型名保持为普通字符串，因此新增模型只需要修改配置。远程供应商的密钥放在环境变量中，配置文件只保存变量名。

DeepSeek 示例

```toml
[llm]
provider = "deepseek"
model = "deepseek-chat"
api_key_env = "DEEPSEEK_API_KEY"
```

Claude 示例

```toml
[llm]
provider = "anthropic"
model = "claude-sonnet-4-5"
api_key_env = "ANTHROPIC_API_KEY"
```

自定义 OpenAI 兼容服务示例

```toml
[llm]
provider = "openai-compatible"
model = "qwen-max"
base_url = "https://dashscope.aliyuncs.com/compatible-mode/v1"
api_key_env = "DASHSCOPE_API_KEY"
```

```powershell
uv run --package my-agent my-agent --config my-agent/configs/website.toml
```

也可以在命令行直接指定，或在上述命令末尾追加参数覆盖文件中的同名设置。

```powershell
uv run --package my-agent my-agent --url "https://example.com/" --task "读取页面主标题并概括用途" --model qwen3:8b --observation dom --executor cdp --headed
```

任务也可以从 UTF-8 文本文件读取，支持中文、多行和 BOM。`--task-file` 覆盖 TOML 中的 `[website].task`，可以搭配配置文件中的起始网址，或用 `--url` 指定。`--task` 和 `--task-file` 二选一。

```powershell
uv run --package my-agent my-agent --config my-agent/configs/website.toml --task-file .\Task.txt
```

命令行也可以选择供应商

```powershell
uv run --package my-agent my-agent --url "https://example.com/" --task "读取页面主标题" --provider deepseek --model deepseek-chat --observation dom --executor cdp --headed
```

网站任务在一个标签页中运行，使用模型决策。每次从全新的浏览器配置启动。登录状态与日常浏览器相互独立。只想运行一次时，保留单个感知方式、单个执行器和 `repeat = 1`。选择两个 `all` 会对同一网站实际执行 16 次任务。

| 设置 | 作用 |
|---|---|
| `observation`、`executor` | 选择下表中的感知方式，以及 `cdp` 或 `pyautogui`。各自支持 `all` |
| `headed` | 显示窗口。命令行用 `--headed` 或 `--no-headed`。PyAutoGUI 需要 Windows 前台窗口，支持可打印 ASCII 输入 |
| `max_steps`、`wait_ms` | 限制模型请求轮数，设置网页初次加载后及每个动作后的等待毫秒数 |
| `llm.provider`、`llm.model` | 选择供应商并填写模型名。模型名不会被程序限制在固定列表中 |
| `llm.api_key_env`、`llm.base_url` | 指定密钥环境变量和可选的兼容接口地址 |
| `output` | 结果目录。相对路径从当前工作目录计算。终端打印回答与结果路径 |
| `[website].expected_text` | 可选。在模型结束后检查最终页面可见文字是否包含该字符串，区分大小写。命令行用 `--expected-text` |

运行记录中的 `provider`、`model`、`start_url`、`final_url` 和 `answer` 分别保存供应商、模型、起始网址、最终网址和回答。API Key 不会写入记录。设置 `expected_text` 时，`success_source` 为 `expected_text`，模型自己的判断单独保存在 `model_success`。省略时，`success_source` 为 `model`，按模型显式报告的成功与否计分，纯文本回答缺少判定时标记为 `unverified`。网站模式的页面事件数和服务端提交次数留空，仅内置实验页提供这些测量值。

## 内置表单实验

省略网址和任务时，程序启动本机回环地址上的表单。统一输入数字 `583104` 并提交一次。服务端收到恰好一次且内容正确的提交时，`success` 为真。默认使用固定动作回放，依次点击输入框、输入、点击提交按钮，每次动作前及最后一次动作后各观察一次。

```powershell
uv run --package my-agent my-agent --observation all --executor cdp
```

Windows 上可运行完整的 16 组。两种执行器都使用有界面浏览器。PyAutoGUI 会移动真实鼠标并使用键盘，运行时保持实验窗口在主屏幕前台，使用英文键盘布局。若启动时窗口未获得焦点，按终端提示切换到本次打开的 Input lab 窗口。运行期间切走会中止该轮输入。鼠标移到主屏幕角落可触发 PyAutoGUI 的紧急停止。

```powershell
uv run --package my-agent my-agent --observation all --executor all --headed
```

指定 `--model` 后由 `[llm]` 选择的供应商决策。Ollama 默认使用本机 `127.0.0.1:11434` 的 OpenAI 兼容接口。使用支持工具调用的模型，截图与混合组还需要图像输入能力。模型通过 Browser Use 循环调用 `observe`、`act`，最后通过 `finish` 或文本交付。每个动作消耗一次观察。实验工具集关闭了 Python 执行和 REPL 表达式交付。

```powershell
uv run --package my-agent my-agent --observation dom --executor cdp --model qwen3:8b --max-steps 16 --repeat 2
```

## 观察内容

| `--observation` | 每次返回给模型的信息 |
|---|---|
| `dom` | 页面主体中的 DOM 层级、文本、控件属性、当前值、焦点、视口矩形及原生下拉框选项 |
| `ax` | Chromium 可访问性树中未忽略的节点 |
| `screenshot` | 视口 PNG，按 CSS 像素归一化 |
| `html_text` | 去掉脚本和样式后的主体 HTML 与可见文本 |
| `browser_state` | URL、标题、加载状态、焦点、可见性、历史长度、滚动位置和视口 |
| `network` | 当前网站同源的 JSON 响应、路径和状态码，内置表单仅记录 `/api/` |
| `webmcp` | 原生 WebMCP 注册的工具名称、描述、参数等元数据，仅发现工具。网站未注册工具时返回空列表，浏览器缺少支持时该轮报错 |
| `hybrid` | 同一次观察的 DOM 树和视口截图 |

执行因素只控制任务中的动作。两组都通过 CDP 启动与连接实验浏览器、打开测试页、等待初始化、获取视口、读取选定的感知数据。网站模式下，每次观察的结构化文本最多保留前 20,000 个字符。所有组均启用相同的 WebMCP 浏览器参数。比较执行器时使用相同的窗口模式、缩放、模型及任务。

点击使用视口 CSS 坐标。PyAutoGUI 通过当前实验进程的 Chromium 渲染窗口矩形换算屏幕坐标。滚动以滚轮刻度表示，正数向下。按键支持 Tab、Enter、Backspace、ArrowUp、ArrowDown 和 Escape。原生下拉框获得焦点后可用方向键切换选项。内置表单文本限定为 1 到 80 个小写英文字母、数字、空格或连字符。网站模式单次输入最多 500 个字符。CDP 用 `Input.insertText` 插入文本，桌面端逐字符输入。

## 记录

默认写入 `my-agent/runs/`，可用 `--output` 修改。每批次生成一个 CSV，每轮按 `run_id` 分目录存放 `run.json` 和截图。固定动作回放只能验证执行和采集链路。分析感知方式对决策的影响时使用同一多模态模型并按 `policy` 区分数据。

- `trace` 包含各轮观察数据、动作参数、CDP 方法和耗时。动作后的固定等待为 150 ms，实测等待单独记录。
- `decisions` 记录模型轮次、工具名和耗时。回放模式跳过模型。
- `page.events` 为实验页捕获的原始事件，用 `page.origin_ms + t` 换算为 Unix 毫秒。服务端 `requests` 和操作记录的 `t_ns` 为 Unix 纳秒。
- `status` 为运行状态，批次通过要求每轮 `status=completed` 且 `success=true`。任一轮失败或未验证时进程退出码为 1。

运行针对这些入口的测试可执行 `uv run --all-packages python -m pytest tests/ci/test_experiment.py tests/ci/test_demo.py`。
