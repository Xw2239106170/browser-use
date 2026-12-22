"""Each observer is restricted to one representation, except explicit DOM + screenshot."""

import base64
import json
from enum import StrEnum
from io import BytesIO

from PIL import Image
from pydantic_ai import BinaryContent

from .page import Page


class Mode(StrEnum):
	DOM = 'dom'
	AX = 'ax'
	SCREENSHOT = 'screenshot'
	HTML_TEXT = 'html_text'
	BROWSER_STATE = 'browser_state'
	NETWORK = 'network'
	WEBMCP = 'webmcp'
	HYBRID = 'hybrid'


DOM_TREE = """(() => {
  function read(node) {
    if (node.nodeType === Node.TEXT_NODE) return node.textContent.trim();
    if (!(node instanceof HTMLElement) || ['SCRIPT','STYLE','NOSCRIPT'].includes(node.tagName)) return;
    const rect = node.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    return {tag:node.localName, id:node.id, name:node.name, type:node.type,
      value:node.value, focused:node === document.activeElement,
      box:[rect.x, rect.y, rect.width, rect.height], children:Array.from(node.childNodes, read).filter(Boolean)};
  }
  return read(document.body);
})()"""

HTML_TEXT = """(() => {
  const html = document.body.cloneNode(true);
  html.querySelectorAll('script,style,noscript').forEach(node => node.remove());
  return {html:html.innerHTML, text:document.body.innerText};
})()"""

BROWSER_STATE = """({url:location.href, title:document.title, ready:document.readyState,
 visibility:document.visibilityState, focused:document.hasFocus(), historyLength:history.length,
 scroll:[scrollX,scrollY], viewport:[innerWidth,innerHeight]})"""


class Observer:
	def __init__(self, page: Page, mode: Mode, url: str, viewport: tuple[int, int]):
		self.page = page
		self.mode = mode
		self.url = url
		self.viewport = viewport
		self.responses = {}

	async def _screenshot(self):
		image = await self.page.call('Page.captureScreenshot', format='png')
		data = base64.b64decode(image['data'])
		# A screenshot pixel should map to the same CSS coordinate under Windows display scaling.
		with Image.open(BytesIO(data)) as png:
			if png.size != self.viewport:
				buffer = BytesIO()
				png.resize(self.viewport, Image.Resampling.LANCZOS).save(buffer, format='PNG')
				data = buffer.getvalue()
		return BinaryContent(data=data, media_type='image/png')

	async def _network(self):
		# A protocol round trip drains queued events before looking up completed JSON responses.
		await self.page.call('Browser.getVersion')
		finished = {e['params']['requestId'] for e in self.page.events if e['method'] == 'Network.loadingFinished'}
		for event in list(self.page.events):
			if event['method'] != 'Network.responseReceived':
				continue
			params = event['params']
			key, response = params['requestId'], params['response']
			if key in self.responses or key not in finished or not response['url'].startswith(self.url + 'api/'):
				continue
			if response['mimeType'] != 'application/json':
				continue
			payload = await self.page.call('Network.getResponseBody', requestId=key)
			raw = base64.b64decode(payload['body']) if payload['base64Encoded'] else payload['body']
			self.responses[key] = dict(path=response['url'][len(self.url) - 1 :], status=response['status'], json=json.loads(raw))
		return list(self.responses.values())

	async def _webmcp(self):
		# Enabling the native domain publishes the current registry. Never invoke a tool to inspect it.
		start = len(self.page.events)
		await self.page.call('WebMCP.enable')
		try:
			await self.page.call('Browser.getVersion')
			tools = {}
			for event in self.page.events[start:]:
				if event['method'] == 'WebMCP.toolsAdded':
					for tool in event['params']['tools']:
						tools[tool['toolId']] = {
							k: tool[k] for k in ('name', 'description', 'inputSchema', 'outputSchema', 'annotations') if k in tool
						}
				elif event['method'] == 'WebMCP.toolsRemoved':
					for tool in event['params']['tools']:
						tools.pop(tool['toolId'], None)
			if not tools:
				raise RuntimeError('No native WebMCP tools reported by the fixture. Check Chromium WebMCP support.')
			return list(tools.values())
		finally:
			await self.page.call('WebMCP.disable')

	async def read(self) -> list:
		match self.mode:
			case Mode.DOM:
				return [{'dom': await self.page.js(DOM_TREE)}]
			case Mode.AX:
				nodes = (await self.page.call('Accessibility.getFullAXTree'))['nodes']
				return [{'ax': [node for node in nodes if not node.get('ignored')]}]
			case Mode.SCREENSHOT | Mode.HYBRID:
				parts = [{'dom': await self.page.js(DOM_TREE)}] if self.mode == Mode.HYBRID else []
				return [*parts, await self._screenshot()]
			case Mode.HTML_TEXT:
				return [await self.page.js(HTML_TEXT)]
			case Mode.BROWSER_STATE:
				return [{'browser_state': await self.page.js(BROWSER_STATE)}]
			case Mode.NETWORK:
				return [{'network': await self._network()}]
			case Mode.WEBMCP:
				return [{'webmcp': await self._webmcp()}]
		raise ValueError(self.mode)
