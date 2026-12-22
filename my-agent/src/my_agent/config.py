"""Validated TOML settings with explicit CLI overrides."""

import argparse
import sys
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, ValidationError, model_validator

from .actions import Backend
from .observation import Mode


class Website(BaseModel):
	model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
	url: AnyHttpUrl
	task: str = Field(min_length=1)
	expected_text: str | None = Field(default=None, min_length=1)


class Settings(BaseModel):
	model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
	website: Website | None = None
	model: str | None = Field(default=None, min_length=1)
	observation: Mode | Literal['all'] = Mode.DOM
	executor: Backend | Literal['all'] = 'cdp'
	headed: bool = False
	repeat: int = Field(default=1, ge=1)
	max_steps: int = Field(default=16, ge=1)
	wait_ms: int = Field(default=150, ge=0)
	output: Path = Path('my-agent/runs')

	@model_validator(mode='after')
	def check_run(self):
		if self.website and not self.model:
			raise ValueError('Website tasks require --model or a model in the TOML file. Replay is local only.')
		if self.executor != 'cdp' and (not self.headed or sys.platform != 'win32'):
			raise ValueError('PyAutoGUI requires Windows and --headed')
		return self


def parse_settings(argv: list[str] | None = None) -> Settings:
	parser = argparse.ArgumentParser(
		description='Run a website task or the built-in form benchmark.', argument_default=argparse.SUPPRESS
	)
	parser.add_argument('--config', type=Path, help='TOML startup configuration. Explicit CLI options take priority.')
	parser.add_argument('--url', help='Starting HTTP(S) URL')
	parser.add_argument('--task', help='Task for the agent on this website')
	parser.add_argument('--expected-text', help='Check for visible text on the final page')
	parser.add_argument('--observation', choices=[*list(Mode), 'all'])
	parser.add_argument('--executor', choices=['cdp', 'pyautogui', 'all'])
	parser.add_argument('--headed', action=argparse.BooleanOptionalAction, help='Show the temporary Chromium window')
	parser.add_argument('--model', help='Local Ollama model with tool calling support')
	parser.add_argument('--repeat', type=int)
	parser.add_argument('--max-steps', type=int)
	parser.add_argument('--wait-ms', type=int, help='Wait after each action, in milliseconds')
	parser.add_argument('--output', type=Path)
	options = vars(parser.parse_args(argv))
	path = options.pop('config', None)
	try:
		data = tomllib.loads(path.read_text(encoding='utf-8-sig')) if path else {}
		overrides = {name: options.pop(name) for name in Website.model_fields if name in options}
		if overrides:
			if not isinstance(data.get('website', {}), dict):
				parser.error('website must be a TOML table')
			data.setdefault('website', {}).update(overrides)
		return Settings.model_validate({**data, **options})
	except (OSError, UnicodeError, tomllib.TOMLDecodeError, ValidationError) as exc:
		parser.error(str(exc))
