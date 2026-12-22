# Web Agent 网页感知与执行实验

每轮使用独立的临时 Chromium 配置和本机回环地址上的表单。为降低中英文输入法对回放的影响，统一输入数字 `583104` 并提交一次。服务端收到恰好一次且内容正确的提交时，`success` 为真。模型自己的判断另存于 `model_success`。

## 运行

从仓库根目录执行。默认使用固定动作回放，依次点击输入框、输入、点击提交按钮，每次动作前及最后一次动作后各观察一次。

```powershell
uv run --package my-agent my-agent --observation all --executor cdp
```

Windows 上可运行完整的 16 组。两种执行器都使用有界面浏览器。PyAutoGUI 会移动真实鼠标并使用键盘，运行时保持实验窗口在主屏幕前台，使用英文键盘布局。若启动时窗口未获得焦点，按终端提示切换到本次打开的 Input lab 窗口。运行期间切走会中止该轮输入。鼠标移到主屏幕角落可触发 PyAutoGUI 的紧急停止。

```powershell
uv run --package my-agent my-agent --observation all --executor all --headed
```

指定 `--model` 后改由本机 Ollama 的 OpenAI 兼容接口（127.0.0.1:11434）决策。使用已安装的、支持工具调用的模型，截图与混合组还需要图像输入能力。模型通过 Browser Use 循环调用 `observe`、`act`，最后通过 `finish` 或文本交付。每个动作消耗一次观察。实验工具集关闭了 Python 执行和 REPL 表达式交付。

```powershell
uv run --package my-agent my-agent --observation dom --executor cdp --model qwen3:8b --max-steps 16 --repeat 2
```

## 观察内容

| `--observation` | 每次返回给模型的信息 |
|---|---|
| `dom` | 页面主体中的 DOM 层级、文本、控件属性、当前值、焦点和视口矩形 |
| `ax` | Chromium 可访问性树中未忽略的节点 |
| `screenshot` | 视口 PNG，按 CSS 像素归一化 |
| `html_text` | 去掉脚本和样式后的主体 HTML 与可见文本 |
| `browser_state` | URL、标题、加载状态、焦点、可见性、历史长度、滚动位置和视口 |
| `network` | 本轮页面实际请求的同源 `/api/` JSON 响应、路径和状态码 |
| `webmcp` | 原生 WebMCP 注册的工具名称、描述、参数等元数据，仅发现工具。浏览器缺少支持时该轮报错 |
| `hybrid` | 同一次观察的 DOM 树和视口截图 |

执行因素只控制任务中的动作。两组都通过 CDP 启动与连接实验浏览器、打开测试页、等待初始化、获取视口、读取选定的感知数据并在决策结束后提取页面事件。所有组均启用相同的 WebMCP 浏览器参数。比较执行器时使用相同的窗口模式、缩放、模型及任务。

点击使用视口 CSS 坐标。PyAutoGUI 通过当前实验进程的 Chromium 渲染窗口矩形换算屏幕坐标。滚动以滚轮刻度表示，正数向下。按键支持 Tab、Enter 和 Backspace。表单文本限定为 1 到 80 个小写英文字母、数字、空格或连字符。CDP 用 `Input.insertText` 插入文本，桌面端逐字符输入，这项差异属于本实验的执行因素。

## 记录

默认写入 `my-agent/runs/`，可用 `--output` 修改。每批次生成一个 CSV，每轮按 `run_id` 分目录存放 `run.json` 和截图。固定动作回放只能验证执行和采集链路。分析感知方式对决策的影响时使用同一多模态模型并按 `policy` 区分数据。

- `trace` 包含各轮观察数据、动作参数、CDP 方法和耗时。动作后的固定等待为 150 ms，实测等待单独记录。
- `decisions` 记录模型轮次、工具名和耗时。回放模式跳过模型。
- `page.events` 为实验页捕获的原始事件，用 `page.origin_ms + t` 换算为 Unix 毫秒。服务端 `requests` 和操作记录的 `t_ns` 为 Unix 纳秒。
- `status` 为运行状态，批次通过要求 `status=completed` 且服务端判定成功。任一轮失败时进程退出码为 1。

运行针对这些入口的测试可执行 `uv run --all-packages python -m pytest tests/ci/test_experiment.py tests/ci/test_demo.py`。
