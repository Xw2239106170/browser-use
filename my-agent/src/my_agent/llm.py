"""Provider-neutral model configuration and construction for the web agent."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any, Callable, Literal
from urllib.parse import urlparse

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, field_validator, model_validator

from browser_use.llm import ChatAnthropic, ChatGoogle, ChatOpenAI

ProviderKind = Literal['openai', 'openai-compatible', 'anthropic', 'google']


@dataclass(frozen=True)
class ProviderSpec:
	"""Transport and credential defaults for one provider family.

	Model names deliberately do not appear here. A provider can add models without a code change.
	"""

	name: str
	kind: ProviderKind
	key_envs: tuple[str, ...] = ()
	default_base_url: str | None = None
	default_api_key: str | None = None
	supports_temperature: bool = False
	supports_reasoning_effort: bool = False


PROVIDER_SPECS: dict[str, ProviderSpec] = {
	'ollama': ProviderSpec(
		'ollama',
		'openai-compatible',
		default_base_url='http://127.0.0.1:11434/v1',
		default_api_key='ollama',
		supports_temperature=True,
	),
	'openai': ProviderSpec(
		'openai',
		'openai',
		key_envs=('OPENAI_API_KEY',),
		supports_temperature=True,
		supports_reasoning_effort=True,
	),
	'deepseek': ProviderSpec(
		'deepseek',
		'openai-compatible',
		key_envs=('DEEPSEEK_API_KEY',),
		default_base_url='https://api.deepseek.com/v1',
		supports_temperature=True,
	),
	'anthropic': ProviderSpec('anthropic', 'anthropic', key_envs=('ANTHROPIC_API_KEY',)),
	'google': ProviderSpec('google', 'google', key_envs=('GOOGLE_API_KEY', 'GEMINI_API_KEY')),
	'openrouter': ProviderSpec(
		'openrouter',
		'openai-compatible',
		key_envs=('OPENROUTER_API_KEY',),
		default_base_url='https://openrouter.ai/api/v1',
		supports_temperature=True,
	),
	'openai-compatible': ProviderSpec(
		'openai-compatible',
		'openai-compatible',
		supports_temperature=True,
	),
}

PROVIDER_ALIASES = {
	'claude': 'anthropic',
	'gemini': 'google',
	'openai_compatible': 'openai-compatible',
	'compatible': 'openai-compatible',
}


def canonical_provider(value: str) -> str:
	name = value.strip().lower()
	name = PROVIDER_ALIASES.get(name, name)
	if name not in PROVIDER_SPECS:
		available = ', '.join(PROVIDER_SPECS)
		raise ValueError(f'Unknown LLM provider {value!r}. Choose one of {available}.')
	return name


class LLMConfig(BaseModel):
	"""Validated configuration for a model endpoint.

	The API key is referenced by environment variable name and is never part of this model.
	"""

	model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
	provider: str = 'ollama'
	model: str = Field(min_length=1)
	api_key_env: str | None = Field(default=None, min_length=1)
	base_url: AnyHttpUrl | None = None
	temperature: float | None = Field(default=None, ge=0, le=2)
	reasoning_effort: Literal['none', 'low', 'medium', 'high'] | None = None

	@field_validator('provider')
	@classmethod
	def normalize_provider(cls, value: str) -> str:
		return canonical_provider(value)

	@field_validator('api_key_env')
	@classmethod
	def validate_key_environment_name(cls, value: str | None) -> str | None:
		if value is not None and not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', value):
			raise ValueError('api_key_env must be a valid environment variable name')
		return value

	@model_validator(mode='after')
	def validate_endpoint(self) -> LLMConfig:
		if self.provider == 'openai-compatible' and self.base_url is None:
			raise ValueError('provider=openai-compatible requires base_url')
		return self


def _api_key(config: LLMConfig, spec: ProviderSpec) -> str | None:
	"""Resolve a key without ever including its value in an error message."""

	environment_names = (config.api_key_env,) if config.api_key_env else spec.key_envs
	for name in environment_names:
		if value := os.environ.get(name, '').strip():
			return value
	if spec.default_api_key is not None:
		return spec.default_api_key
	if spec.name == 'openai-compatible' and urlparse(str(config.base_url)).hostname in {'localhost', '127.0.0.1', '::1'}:
		return 'local'
	if environment_names:
		raise ValueError(f'{spec.name} requires an API key. Set {" or ".join(environment_names)}.')
	if spec.name == 'openai-compatible':
		raise ValueError('provider=openai-compatible requires api_key_env for a non-local endpoint')
	return None


def _openai_llm(
	config: LLMConfig,
	spec: ProviderSpec,
	api_key: str | None,
	chat_openai_cls: Callable[..., Any],
) -> Any:
	if config.reasoning_effort is not None and not spec.supports_reasoning_effort:
		raise ValueError(f'provider={spec.name} does not support reasoning_effort')
	base_url = str(config.base_url) if config.base_url else spec.default_base_url
	kwargs: dict[str, Any] = {'model': config.model, 'api_key': api_key}
	if base_url:
		kwargs['base_url'] = base_url
	if config.temperature is not None:
		kwargs['temperature'] = config.temperature
	if config.reasoning_effort is not None:
		kwargs['reasoning_effort'] = config.reasoning_effort
	return chat_openai_cls(**kwargs)


def create_llm(
	config: LLMConfig,
	*,
	chat_openai_cls: Callable[..., Any] = ChatOpenAI,
	chat_anthropic_cls: Callable[..., Any] = ChatAnthropic,
	chat_google_cls: Callable[..., Any] = ChatGoogle,
) -> Any:
	"""Create the browser-use chat wrapper selected by ``config``.

	The constructor is injectable for tests, so provider construction never requires a live API call.
	"""

	spec = PROVIDER_SPECS[config.provider]
	if config.temperature is not None and not spec.supports_temperature:
		raise ValueError(f'provider={spec.name} does not support temperature')
	api_key = _api_key(config, spec)

	if spec.kind in ('openai', 'openai-compatible'):
		return _openai_llm(config, spec, api_key, chat_openai_cls)
	if config.base_url is not None:
		raise ValueError(f'provider={spec.name} does not support base_url')
	if config.reasoning_effort is not None:
		raise ValueError(f'provider={spec.name} does not support reasoning_effort')
	if spec.kind == 'anthropic':
		return chat_anthropic_cls(config.model, api_key=api_key)
	if spec.kind == 'google':
		return chat_google_cls(config.model, api_key=api_key)
	raise AssertionError(f'Unhandled provider kind {spec.kind!r}')


__all__ = ['LLMConfig', 'PROVIDER_SPECS', 'canonical_provider', 'create_llm']
