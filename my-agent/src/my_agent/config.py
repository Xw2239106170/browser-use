"""Validated TOML settings with explicit CLI overrides."""

import argparse
import sys
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, ValidationError, model_validator

from .actions import Backend
from .llm import LLMConfig
from .observation import Mode


class Website(BaseModel):
	model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
	url: AnyHttpUrl
	task: str = Field(min_length=1)
	expected_text: str | None = Field(default=None, min_length=1)


class Settings(BaseModel):
	model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
	website: Website | None = None
	llm: LLMConfig | None = None
	observation: Mode | Literal['all'] = Mode.DOM
	executor: Backend | Literal['all'] = 'cdp'
	headed: bool = False
	repeat: int = Field(default=1, ge=1)
	max_steps: int = Field(default=16, ge=1)
	wait_ms: int = Field(default=150, ge=0)
	output: Path = Path('my-agent/runs')

	@model_validator(mode='before')
	@classmethod
	def migrate_legacy_model_config(cls, data):
		if not isinstance(data, dict):
			return data
		data = dict(data)
		legacy_names = ('model', 'provider', 'api_key_env', 'base_url', 'temperature', 'reasoning_effort')
		legacy = {name: data.pop(name) for name in legacy_names if name in data}
		if legacy:
			llm = data.get('llm')
			if llm is None:
				data['llm'] = legacy
			elif isinstance(llm, dict):
				data['llm'] = {**legacy, **llm}
			else:
				raise ValueError('llm must be a TOML table')
		return data

	@model_validator(mode='after')
	def check_run(self):
		if self.website and not self.llm:
			raise ValueError('Website tasks require --model or a model in the TOML file. Replay is local only.')
		if self.executor != 'cdp' and (not self.headed or sys.platform != 'win32'):
			raise ValueError('PyAutoGUI requires Windows and --headed')
		return self

	@property
	def model(self) -> str | None:
		"""Compatibility view for callers that used ``Settings.model`` before provider support."""
		return self.llm.model if self.llm else None


def parse_settings(argv: list[str] | None = None) -> Settings:
	parser = argparse.ArgumentParser(
		description='Run a website task or the built-in form benchmark.', argument_default=argparse.SUPPRESS
	)
	parser.add_argument('--config', type=Path, help='TOML startup configuration. Explicit CLI options take priority.')
	parser.add_argument('--url', help='Starting HTTP(S) URL')
	task_args = parser.add_mutually_exclusive_group()
	task_args.add_argument('--task', help='Task for the agent on this website')
	task_args.add_argument('--task-file', type=Path, help='Read the website task from a UTF-8 text file')
	parser.add_argument('--expected-text', help='Check for visible text on the final page')
	parser.add_argument('--observation', choices=[*list(Mode), 'all'])
	parser.add_argument('--executor', choices=['cdp', 'pyautogui', 'all'])
	parser.add_argument('--headed', action=argparse.BooleanOptionalAction, help='Show the temporary Chromium window')
	parser.add_argument('--provider', help='LLM provider, such as ollama, openai, deepseek or anthropic')
	parser.add_argument('--model', help='Model name. The name is passed to the selected provider unchanged')
	parser.add_argument('--api-key-env', help='Environment variable containing the provider API key')
	parser.add_argument('--base-url', help='Override the provider endpoint, for OpenAI-compatible services')
	parser.add_argument('--temperature', type=float)
	parser.add_argument('--reasoning-effort', choices=['none', 'low', 'medium', 'high'])
	parser.add_argument('--repeat', type=int)
	parser.add_argument('--max-steps', type=int)
	parser.add_argument('--wait-ms', type=int, help='Wait after each action, in milliseconds')
	parser.add_argument('--output', type=Path)
	options = vars(parser.parse_args(argv))
	path = options.pop('config', None)
	task_file = options.pop('task_file', None)
	try:
		data = tomllib.loads(path.read_text(encoding='utf-8-sig')) if path else {}
		if task_file is not None:
			options['task'] = task_file.read_text(encoding='utf-8-sig')
		overrides = {name: options.pop(name) for name in Website.model_fields if name in options}
		if overrides:
			if not isinstance(data.get('website', {}), dict):
				parser.error('website must be a TOML table')
			data.setdefault('website', {}).update(overrides)
		llm_options = {
			name: options.pop(name)
			for name in ('provider', 'model', 'api_key_env', 'base_url', 'temperature', 'reasoning_effort')
			if name in options
		}
		if llm_options:
			if data.get('llm') is not None and not isinstance(data['llm'], dict):
				parser.error('llm must be a TOML table')
			data.setdefault('llm', {}).update(llm_options)
		return Settings.model_validate({**data, **options})
	except (OSError, UnicodeError, tomllib.TOMLDecodeError, ValidationError) as exc:
		parser.error(str(exc))
