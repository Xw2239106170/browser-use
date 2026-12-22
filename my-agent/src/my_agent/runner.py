"""One isolated browser and one local task per trial. Replay and LLM share the tool boundary."""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from uuid import uuid4

from pydantic_ai import BinaryContent, Tool

from browser_use.agent.loop import Session, build_agent, run
from browser_use.llm import ChatOpenAI, resolve_model
from browser_use.repl import Repl
from browser_use.telemetry.recorder import RunRecorder

from .actions import Action, Backend, CDPExecutor, DesktopExecutor
from .analysis import summarize, write_summary
from .fixture import CODE, TASK, fixture
from .observation import Mode, Observer
from .page import local_page

INSTRUCTIONS = """Work on the open local test form only. Call observe before every action. Use act with one
action at a time. Click coordinates are CSS viewport pixels. For keyboard navigation Tab focuses the first
field on a fresh page. Enter submits. Input must be lowercase ASCII letters, digits, spaces or hyphens.
Use only evidence available in the selected observation. After submitting, observe once, then finish.
If submission cannot be verified, report that uncertainty. Never submit twice."""
REPLAY = (
	Action(kind='click', x=100, y=165),
	Action(kind='type_text', text=CODE),
	# An IME can consume Enter to commit a composition instead of submitting the form.
	Action(kind='click', x=80, y=220),
)


class Trial:
	def __init__(self, observer: Observer, executor: CDPExecutor | DesktopExecutor, record: dict, directory: Path):
		self.observer = observer
		self.executor = executor
		self.record = record
		self.directory = directory
		self.can_act = False
		self.failure = None

	async def observe(self) -> list:
		"""Read the selected representation of the current page."""
		if self.failure:
			raise RuntimeError('Trial aborted')
		self.can_act = False
		log = self.record['trace']
		page = self.observer.page
		start = len(page.methods)
		t = time.time_ns()
		started = time.perf_counter_ns()
		try:
			parts = await self.observer.read()
		except Exception as exc:
			self.failure = str(exc)
			raise
		elapsed = (time.perf_counter_ns() - started) / 1e6
		data = []
		for part in parts:
			if isinstance(part, BinaryContent):
				path = self.directory / f'view-{len(log)}.png'
				path.write_bytes(part.data)
				data.append({'screenshot': path.name})
			else:
				data.append(part)
		log.append(dict(kind='observe', t_ns=t, elapsed_ms=elapsed, methods=page.methods[start:], data=data))
		self.can_act = True
		return parts

	async def act(self, action: Action) -> str:
		"""Execute one action. Fields are click(x,y), type_text(text), press_key(key) or scroll(amount)."""
		if not self.can_act or self.failure:
			raise ValueError('Observe the page before acting')
		width, height = self.record['viewport']
		if action.kind == 'click' and (action.x >= width or action.y >= height):
			raise ValueError('Click outside viewport')
		self.can_act = False
		page = self.observer.page
		start = len(page.methods)
		event: dict = dict(kind='act', t_ns=time.time_ns(), action=action.model_dump(exclude_none=True))
		self.record['trace'].append(event)
		started = time.perf_counter_ns()
		try:
			await self.executor.execute(action)
		except Exception as exc:
			self.failure = str(exc)
			event['error'] = str(exc)
			raise
		finally:
			event.update(elapsed_ms=(time.perf_counter_ns() - started) / 1e6, methods=page.methods[start:])
		wait = time.perf_counter_ns()
		await asyncio.sleep(self.record['wait_ms'] / 1000)
		event['wait_ms'] = (time.perf_counter_ns() - wait) / 1e6
		return 'Dispatched'

	async def decide(self, llm, max_steps: int):
		model, settings = resolve_model(llm)
		agent = build_agent(
			model,
			model_settings=settings,
			instructions=INSTRUCTIONS,
			enable_repl=False,
			tools=[Tool(self.observe, sequential=True), Tool(self.act, sequential=True)],
		)
		# Session uses the workspace for partial results. No worker is started for this tool set.
		session = Session(
			repl=Repl(self.directory), max_steps=max_steps, timeout_s=300, rec=RunRecorder(frozenset({'observe', 'act'}))
		)
		history = await run(agent, TASK, session, model.model_name)
		self.record['decisions'] = [dict(step=i, model_ms=s.model_ms, tools=s.tools) for i, s in enumerate(session.rec.steps, 1)]
		self.record.update(status=history.status, answer=history.text, model_success=history.success, error=history.error)
		if self.failure:
			raise RuntimeError(self.failure)

	async def replay(self):
		for action in REPLAY:
			await self.observe()
			await self.act(action)
		await self.observe()
		self.record['status'] = 'completed'


async def run_trial(output: Path, mode: Mode, backend: Backend, *, headless: bool, llm=None, max_steps: int = 16):
	if backend == 'pyautogui' and headless:
		raise ValueError('PyAutoGUI requires a visible window')
	run_id = uuid4().hex
	directory = output / run_id
	directory.mkdir(parents=True)
	record = dict(
		run_id=run_id,
		task=TASK,
		observation=mode.value,
		executor=backend,
		headless=headless,
		policy='replay' if llm is None else 'agent',
		model=getattr(llm, 'model', None),
		max_steps=max_steps,
		wait_ms=150,
		trace=[],
		status='error',
		success=False,
		started_ns=time.time_ns(),
	)
	try:
		with fixture() as (url, requests):
			record['requests'] = requests
			async with local_page(headless) as (page, version, pid):
				record.update(browser=version, cdp_methods=page.methods)
				if mode == Mode.NETWORK:
					await page.call('Network.enable')
				await page.navigate(url)
				if not headless:
					await page.call('Page.bringToFront')
				viewport = await page.js('[innerWidth,innerHeight,devicePixelRatio]')
				record.update(viewport=viewport[:2], pixel_ratio=viewport[2])
				observer = Observer(page, mode, url, tuple(viewport[:2]))
				executor = CDPExecutor(page) if backend == 'cdp' else DesktopExecutor(pid, tuple(viewport[:2]))
				if isinstance(executor, DesktopExecutor):
					record['pyautogui_pause_s'] = executor.gui.PAUSE
					await executor.wait_for_focus()
				await page.js('window.trialEvents.length = 0')
				record['trial_started_ns'] = time.time_ns()
				trial = Trial(observer, executor, record, directory)
				try:
					if llm is None:
						await trial.replay()
					else:
						await trial.decide(llm, max_steps)
				finally:
					# Independent measurement after decisions end. Never returned to the model.
					record['page'] = await page.js('({origin_ms:performance.timeOrigin,events:window.trialEvents})')
			submissions = [r['valid'] for r in requests if r['method'] == 'POST']
			record['success'] = submissions == [True]
	except Exception as exc:
		record.update(status='error', error=f'{type(exc).__name__}: {exc}')
	finally:
		record['ended_ns'] = time.time_ns()
		path = directory / 'run.json'
		path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
	return record


async def batch(args):
	modes = list(Mode) if args.observation == 'all' else [Mode(args.observation)]
	backends: list[Backend] = ['cdp', 'pyautogui'] if args.executor == 'all' else [args.executor]
	llm = ChatOpenAI(model=args.model, base_url='http://127.0.0.1:11434/v1', api_key='ollama') if args.model else None
	failed = 0
	rows = []
	for _ in range(args.repeat):
		for mode in modes:
			for backend in backends:
				row = await run_trial(args.output, mode, backend, headless=not args.headed, llm=llm, max_steps=args.max_steps)
				ok = row['status'] == 'completed' and row['success']
				rows.append(summarize(row))
				failed += int(not ok)
				print(
					mode.value,
					backend,
					row['status'],
					'pass' if ok else 'fail',
					args.output / row['run_id'] / 'run.json',
					row.get('error') or '',
					flush=True,
				)
	summary = args.output / f'batch-{rows[0]["run_id"]}.csv'
	write_summary(summary, rows)
	print(f'{len(rows) - failed}/{len(rows)} passed. {summary}')
	return int(failed > 0)


def main():
	parser = argparse.ArgumentParser(description='Local Web Agent form benchmark. Defaults to deterministic replay.')
	parser.add_argument('--observation', choices=[*list(Mode), 'all'], default='dom')
	parser.add_argument('--executor', choices=['cdp', 'pyautogui', 'all'], default='cdp')
	parser.add_argument('--headed', action='store_true', help='Show the temporary Chromium window')
	parser.add_argument('--model', help='Use this local Ollama model instead of replay')
	parser.add_argument('--repeat', type=int, default=1)
	parser.add_argument('--max-steps', type=int, default=16)
	parser.add_argument('--output', type=Path, default=Path('my-agent/runs'))
	args = parser.parse_args()
	if args.repeat < 1 or args.max_steps < 1:
		parser.error('repeat and max-steps must be positive')
	if args.executor != 'cdp' and (not args.headed or sys.platform != 'win32'):
		parser.error('PyAutoGUI requires Windows and --headed')
	return asyncio.run(batch(args))
