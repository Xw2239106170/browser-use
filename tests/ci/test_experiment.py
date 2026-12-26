"""Local-only regression checks for the experiment workspace member."""

import csv
import json
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import script
from pydantic import ValidationError
from pydantic_ai import BinaryContent
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel


@pytest.fixture
def lab(monkeypatch):
	# Root-only uv sync does not install other workspace members.
	monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / 'my-agent' / 'src'))
	from my_agent import runner

	return runner


@pytest.mark.parametrize('mode', ['dom', 'ax', 'screenshot', 'html_text', 'browser_state', 'network', 'webmcp', 'hybrid'])
async def test_observation_isolation_and_replay(lab, chrome_binary, tmp_path, mode):
	row = await lab.run_trial(tmp_path, lab.Mode(mode), 'cdp', headless=True)
	if mode == 'webmcp' and 'WebMCP' in (row.get('error') or ''):
		if "wasn't found" in row['error'] or 'No native WebMCP tools' in row['error']:
			pytest.skip(row['error'])
	assert row['status'] == 'completed' and row['success'], row.get('error')
	trial_dir = tmp_path / row['run_id']
	assert json.loads((trial_dir / 'run.json').read_text(encoding='utf-8')) == row
	observations = [step for step in row['trace'] if step['kind'] == 'observe']
	assert len(observations) == 4
	assert all(step['elapsed_ms'] > 0 for step in row['trace'])
	for step in observations:
		keys = {key for part in step['data'] for key in part}
		assert keys == {'hybrid': {'dom', 'screenshot'}, 'html_text': {'html', 'text'}}.get(mode, {mode})
		if mode in ('screenshot', 'hybrid'):
			assert (trial_dir / step['data'][-1]['screenshot']).read_bytes().startswith(b'\x89PNG')
		if mode == 'screenshot':
			assert step['methods'] == ['Page.captureScreenshot']
		if mode == 'ax':
			assert step['methods'] == ['Accessibility.getFullAXTree']
	if mode == 'webmcp':
		assert observations[0]['data'][0]['webmcp'][0]['name'] == 'submit_code'
		assert 'WebMCP.invokeTool' not in row['cdp_methods']
	if mode == 'network':
		assert observations[-1]['data'][0]['network'][-1]['json'] == {'status': 'Accepted'}
	assert [(e['type'], e['target']) for e in row['page']['events'] if e['type'] in ('click', 'submit')] == [
		('click', 'code'),
		('click', 'BUTTON'),
		('submit', 'FORM'),
	]


async def test_experiment_model_gets_only_selected_tools_and_real_image(lab, chrome_binary, tmp_path):
	seen = []

	def respond(messages, info):
		seen.append(messages)
		if len(seen) == 1:
			assert {t.name for t in info.function_tools} == {'act', 'observe'}
			assert {t.name for t in info.output_tools} == {'finish'}
			return ModelResponse(parts=[ToolCallPart('observe', {})])
		assert any(
			isinstance(item, BinaryContent)
			for part in messages[-1].parts
			if isinstance(getattr(part, 'content', None), list)
			for item in part.content
		)
		return ModelResponse(parts=[ToolCallPart('finish', {'result': 'Observed', 'success': True})])

	row = await lab.run_trial(tmp_path, lab.Mode.SCREENSHOT, 'cdp', headless=True, llm=FunctionModel(respond), max_steps=2)
	assert row['status'] == 'completed', row.get('error')
	assert row['model_success'] and not row['success']
	assert row['decisions'][0]['tools'] == ['observe']


async def test_agent_submits_via_structured_actions(lab, chrome_binary, tmp_path):
	turns = []
	for action in lab.REPLAY:
		turns.extend([('observe', {}), ('act', {'action': action.model_dump(exclude_none=True)})])
	model, _ = script(*turns, ('observe', {}), ('finish', {'result': 'Submitted', 'success': True}))
	row = await lab.run_trial(tmp_path, lab.Mode.DOM, 'cdp', headless=True, llm=model)
	assert row['status'] == 'completed' and row['success'], row.get('error') or row['trace']


async def test_desktop_routing_and_calibration(lab, monkeypatch):
	from my_agent.actions import DesktopExecutor, screen_point

	assert screen_point(100, 50, (800, 600), (10, 20, 1210, 920)) == (160, 95)
	with pytest.raises(ValidationError):
		lab.Action(kind='click', x=20)
	with pytest.raises(ValidationError):
		lab.Action(kind='type_text', text='code', key='Enter')
	events = []

	class GUI:
		def onScreen(self, *point):
			return True

		def click(self, *point):
			events.append(point)

		def write(self, key, **kwargs):
			events.append(key)

		def press(self, key):
			events.append(key)

		def scroll(self, amount, *point):
			events.append((amount, *point))

	desktop = DesktopExecutor.__new__(DesktopExecutor)
	desktop.gui = GUI()
	desktop.viewport = (800, 600)
	monkeypatch.setattr(desktop, '_foreground', lambda: 1)
	monkeypatch.setattr(desktop, '_viewport_rect', lambda: (10, 20, 1210, 920))
	for action in (*lab.REPLAY, lab.Action(kind='press_key', key='Enter'), lab.Action(kind='scroll', amount=2)):
		await desktop.execute(action)
	assert events == [(160, 267), *lab.CODE, (130, 350), 'enter', (-2, 11, 21)]


async def test_desktop_stops_typing_when_foreground_changes(lab, monkeypatch):
	from unittest.mock import Mock

	desktop = lab.DesktopExecutor.__new__(lab.DesktopExecutor)
	desktop.gui = Mock()
	monkeypatch.setattr(desktop, '_foreground', Mock(side_effect=[1, 1, RuntimeError('lost foreground focus')]))
	with pytest.raises(RuntimeError, match='lost foreground focus'):
		await desktop.execute(lab.Action(kind='type_text', text='123'))
	desktop.gui.write.assert_called_once_with('1', _pause=False)


def test_website_config_and_cli_overrides(lab, tmp_path):
	path = tmp_path / 'website.toml'
	path.write_text(
		'model="qwen3:8b"\nheaded=true\nmax_steps=30\nwait_ms=750\n[website]\nurl="https://example.com/"\ntask="Read title"\n',
		encoding='utf-8',
	)
	config = lab.parse_settings(
		['--config', str(path), '--url', 'https://example.org/catalog', '--task', '查看目录', '--no-headed']
	)
	assert str(config.website.url) == 'https://example.org/catalog'
	assert config.website.task == '查看目录' and not config.headed and config.model == 'qwen3:8b'
	assert config.llm is not None and config.llm.provider == 'ollama'
	assert config.wait_ms == 750 and config.max_steps == 30
	assert lab.parse_settings([]).website is None


def test_website_task_file_overrides_inline_config(lab, tmp_path):
	config = tmp_path / 'website.toml'
	config.write_text('model="local"\n[website]\nurl="https://example.org/"\ntask="Old task"\n', encoding='utf-8')
	task_file = tmp_path / 'Task.txt'
	task_file.write_text('阅读活动指南\n总结到场时间', encoding='utf-8-sig')
	settings = lab.parse_settings(['--config', str(config), '--task-file', str(task_file)])
	assert settings.website is not None
	assert settings.website.task == '阅读活动指南\n总结到场时间'


def test_llm_provider_factory_uses_provider_defaults(lab, monkeypatch):
	from my_agent.llm import LLMConfig

	monkeypatch.setenv('DEEPSEEK_API_KEY', 'deepseek-test-key')
	config = LLMConfig(provider='deepseek', model='deepseek-chat')
	llm = lab.create_llm(config, chat_openai_cls=lambda **kwargs: kwargs)
	assert llm == {
		'model': 'deepseek-chat',
		'api_key': 'deepseek-test-key',
		'base_url': 'https://api.deepseek.com/v1',
	}

	config = LLMConfig(provider='openai', model='gpt-test')
	monkeypatch.setenv('OPENAI_API_KEY', 'openai-test-key')
	llm = lab.create_llm(config, chat_openai_cls=lambda **kwargs: kwargs)
	assert llm == {'model': 'gpt-test', 'api_key': 'openai-test-key'}


def test_llm_provider_factory_supports_native_anthropic_and_custom_endpoint(lab, monkeypatch):
	from my_agent.llm import LLMConfig

	monkeypatch.setenv('ANTHROPIC_API_KEY', 'anthropic-test-key')
	anthropic = lab.create_llm(
		LLMConfig(provider='claude', model='claude-test'),
		chat_anthropic_cls=lambda *args, **kwargs: (args, kwargs),
	)
	assert anthropic == (('claude-test',), {'api_key': 'anthropic-test-key'})

	monkeypatch.setenv('CUSTOM_API_KEY', 'custom-test-key')
	custom = lab.create_llm(
		LLMConfig(
			provider='openai-compatible',
			model='custom-model',
			base_url='https://llm.example.test/v1',
			api_key_env='CUSTOM_API_KEY',
		),
		chat_openai_cls=lambda **kwargs: kwargs,
	)
	assert custom['base_url'] == 'https://llm.example.test/v1'
	assert custom['api_key'] == 'custom-test-key'


def test_llm_provider_factory_fails_before_browser_for_missing_key(lab, monkeypatch):
	from my_agent.llm import LLMConfig

	monkeypatch.delenv('DEEPSEEK_API_KEY', raising=False)
	with pytest.raises(ValueError, match='DEEPSEEK_API_KEY'):
		lab.create_llm(LLMConfig(provider='deepseek', model='deepseek-chat'))
	with pytest.raises(ValueError, match='api_key_env'):
		lab.create_llm(
			LLMConfig(provider='openai-compatible', model='remote-model', base_url='https://llm.example.test/v1')
		)
	local = lab.create_llm(
		LLMConfig(provider='openai-compatible', model='local-model', base_url='http://127.0.0.1:8000/v1'),
		chat_openai_cls=lambda **kwargs: kwargs,
	)
	assert local['api_key'] == 'local'


def test_llm_cli_overrides_provider_config(lab, tmp_path, monkeypatch):
	path = tmp_path / 'llm.toml'
	path.write_text(
		'[llm]\nprovider="openai"\nmodel="gpt-config"\napi_key_env="OPENAI_API_KEY"\n'
		'[website]\nurl="https://example.org"\ntask="Read title"\n',
		encoding='utf-8',
	)
	config = lab.parse_settings(
		['--config', str(path), '--provider', 'deepseek', '--model', 'deepseek-chat', '--api-key-env', 'DEEPSEEK_API_KEY']
	)
	assert config.llm is not None
	assert config.llm.provider == 'deepseek'
	assert config.llm.model == 'deepseek-chat'
	assert config.llm.api_key_env == 'DEEPSEEK_API_KEY'


@pytest.mark.parametrize(
	'args',
	[
		['--url', 'https://example.org', '--task', 'Read title'],
		['--url', 'https://example.org', '--model', 'local'],
		['--task', 'Read title', '--model', 'local'],
		['--url', 'file:///index.html', '--task', 'Read title', '--model', 'local'],
	],
)
def test_invalid_website_settings_rejected_before_launch(lab, args):
	with pytest.raises(SystemExit) as exc:
		lab.parse_settings(args)
	assert exc.value.code == 2


@pytest.fixture
def website_server(tmp_path):
	site = tmp_path / 'site'
	site.mkdir()
	with ThreadingHTTPServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(site))) as server:
		thread = Thread(target=server.serve_forever, daemon=True)
		thread.start()
		try:
			yield site, f'http://127.0.0.1:{server.server_port}'
		finally:
			server.shutdown()
			thread.join()


async def test_cdp_selects_native_option_with_keyboard(lab, chrome_binary):
	from my_agent.observation import DOM_TREE

	async with lab.local_page(headless=True) as (page, _, _):
		await page.navigate(
			'data:text/html,<select><option value="" disabled selected>Choose a time</option>'
			'<option value="sat">Saturday</option><option value="sun">Sunday</option></select>'
		)
		executor = lab.CDPExecutor(page)
		await executor.execute(lab.Action(kind='press_key', key='Tab'))
		await executor.execute(lab.Action(kind='press_key', key='ArrowDown'))
		select = (await page.js(DOM_TREE))['children'][0]
		assert select['focused'] and select['value'] == 'sat'
		assert select['options'] == [
			{'label': 'Choose a time', 'disabled': True, 'selected': False},
			{'label': 'Saturday', 'disabled': False, 'selected': True},
			{'label': 'Sunday', 'disabled': False, 'selected': False},
		]


def test_configured_website_task_uses_real_navigation_and_page_verdict(
	lab, chrome_binary, tmp_path, monkeypatch, capsys, website_server
):
	site, origin = website_server
	(site / 'start.html').write_text(
		'<meta charset="utf-8"><form action="result.html"><input name="q" autofocus></form>', encoding='utf-8'
	)
	(site / 'result.html').write_text('<meta charset="utf-8"><h1>查询完成</h1>', encoding='utf-8')
	task = '搜索浏览器'
	model, seen = script(
		('observe', {}),
		('act', {'action': {'kind': 'type_text', 'text': '浏览器'}}),
		('observe', {}),
		('act', {'action': {'kind': 'press_key', 'key': 'Enter'}}),
		('observe', {}),
		('finish', {'result': 'Search completed', 'success': False}),
	)
	monkeypatch.setattr(lab, 'ChatOpenAI', lambda **kwargs: model)
	monkeypatch.setattr(lab, 'fixture', lambda: pytest.fail('Website mode started the built-in form'))
	output = tmp_path / 'results'
	config = tmp_path / 'run.toml'
	url = f'{origin}/start.html'
	config.write_text(f'model="local"\n[website]\nurl="{url}"\ntask="{task}"\nexpected_text="查询完成"\n', encoding='utf-8-sig')
	monkeypatch.setattr(sys, 'argv', ['my-agent', '--config', str(config), '--output', str(output), '--wait-ms', '500'])
	assert lab.main() == 0, capsys.readouterr()
	assert task in str(seen[0])
	assert 'Search completed' in capsys.readouterr().out
	row = json.loads(next(output.glob('*/run.json')).read_text(encoding='utf-8'))
	assert row['success'] and not row['model_success'] and row['success_source'] == 'expected_text'
	assert row['start_url'] == url and row['wait_ms'] == 500
	final = urlsplit(row['final_url'])
	assert final.path == '/result.html' and parse_qs(final.query) == {'q': ['浏览器']}
	assert 'page' not in row and 'requests' not in row
	with next(output.glob('batch-*.csv')).open(encoding='utf-8-sig') as file:
		summary = next(csv.DictReader(file))
	assert summary['submissions'] == summary['input_events'] == '' and summary['success'] == 'True'


async def test_website_network_reads_same_origin_json_outside_fixture_api(lab, chrome_binary, tmp_path, website_server):
	site, origin = website_server
	(site / 'catalog').mkdir()
	(site / 'catalog' / 'index.html').write_text('<script>fetch("/items.json")</script>', encoding='utf-8')
	(site / 'items.json').write_text('{"items":["pen"]}', encoding='utf-8')
	model, _ = script(('observe', {}), ('finish', {'result': 'pen', 'success': True}))
	website = lab.Website(url=f'{origin}/catalog/', task='List the items')
	row = await lab.run_trial(tmp_path, lab.Mode.NETWORK, 'cdp', headless=True, llm=model, website=website, wait_ms=500)
	assert row['success'] and row['success_source'] == 'model', row.get('error')
	assert row['trace'][0]['data'] == [{'network': [{'path': '/items.json', 'status': 200, 'json': {'items': ['pen']}}]}]
