import asyncio
import os
import sys
from contextlib import suppress

from my_agent.llm import LLMConfig, create_llm

from browser_use import Agent, Browser, ChatOpenAI


def demo_llm():
	"""Build the interactive demo model from environment variables.

	The workspace runner uses TOML and CLI settings. The small demo keeps its interactive interface and
	uses the same provider factory through ``DEMO_*`` variables.
	"""

	provider = os.environ.get('DEMO_PROVIDER', 'ollama')
	model = os.environ.get('DEMO_MODEL', 'qwen3:8b')
	base_url = os.environ.get('DEMO_BASE_URL', '').strip() or None
	api_key_env = os.environ.get('DEMO_API_KEY_ENV', '').strip() or None
	config = LLMConfig(provider=provider, model=model, base_url=base_url, api_key_env=api_key_env)
	return create_llm(config, chat_openai_cls=ChatOpenAI)


async def main() -> int:
	try:
		task = input('请输入 Agent 任务：').strip()
	except EOFError:
		task = ''
	if not task:
		print('请提供一条 Agent 任务。', file=sys.stderr)
		return 2

	try:
		llm = demo_llm()
	except (ImportError, ValueError) as exc:
		print(f'模型配置错误: {exc}', file=sys.stderr)
		return 2
	cdp_url = os.environ.get('DEMO_CDP_URL', '').strip()
	browser = Browser(cdp_url=cdp_url, keep_alive=True) if cdp_url else Browser('chromium', keep_alive=True)
	agent = Agent(task=task, llm=llm, browser=browser, use_vision=False)
	try:
		async with agent:
			result = await agent.run(max_steps=30)
		answer = result.final_result()
		if answer:
			print(answer)
		failed = not result.is_done() or result.is_successful() is False
		if failed:
			print(f'任务未完成（{result.status}）。{result.error or ""}', file=sys.stderr)
			if result.partial is not None:
				print(result.partial)
		if browser.name is not None:
			with suppress(EOFError):
				input('浏览器保持打开。查看完毕后，按 Enter 结束程序。')
		return int(failed)
	finally:
		await browser.stop()


def desktop_test() -> None:
	import time

	import pyautogui

	pyautogui.FAILSAFE = True
	input('按回车后，在 5 秒内将鼠标移动到实验网页的文本输入框')
	time.sleep(5)
	x, y = pyautogui.position()
	print(f'目标坐标: ({x}, {y})')
	pyautogui.click(x, y)
	pyautogui.write('agent-test')


if __name__ == '__main__':
	if sys.argv[1:] == ['--desktop-test']:
		desktop_test()
	else:
		raise SystemExit(asyncio.run(main()))
