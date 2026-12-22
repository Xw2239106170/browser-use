"""Local-only regression checks for the experiment workspace member."""

import json
from pathlib import Path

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
