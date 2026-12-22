"""Serial CDP connection to the experiment's own temporary local browser."""

import asyncio
import json
from contextlib import asynccontextmanager

from websockets.asyncio.client import connect

from browser_use.browser.local import LocalBrowser


class Page:
	def __init__(self, socket):
		self.socket = socket
		self.session = None
		self.sequence = 0
		self.methods = []
		self.events = []

	async def call(self, method: str, **params):
		self.sequence += 1
		command = dict(id=self.sequence, method=method, params=params)
		if self.session:
			command['sessionId'] = self.session
		self.methods.append(method)
		timeout = 30 if method == 'Page.navigate' else 10
		try:
			async with asyncio.timeout(timeout):
				await self.socket.send(json.dumps(command))
				while True:
					msg = json.loads(await self.socket.recv())
					if msg.get('id') == self.sequence:
						if 'error' in msg:
							raise RuntimeError(f'{method}: {msg["error"]["message"]}')
						return msg['result']
					if msg.get('sessionId') == self.session and 'method' in msg:
						self.events.append(msg)
		except TimeoutError as exc:
			raise TimeoutError(f'{method} did not reply within {timeout}s') from exc

	async def js(self, expression: str):
		result = await self.call('Runtime.evaluate', expression=expression, returnByValue=True, awaitPromise=True)
		if 'exceptionDetails' in result:
			raise RuntimeError(str(result['exceptionDetails']['text']))
		return result['result'].get('value')

	async def navigate(self, url: str):
		await self.call('Page.enable')
		await self.call('Page.setLifecycleEventsEnabled', enabled=True)
		result = await self.call('Page.navigate', url=url)
		if 'errorText' in result:
			raise RuntimeError(result['errorText'])

		# A new tab can deliver about:blank's load event during navigation.
		def loaded(event):
			return (
				event.get('sessionId') == self.session
				and event.get('method') == 'Page.lifecycleEvent'
				and event['params']['name'] == 'load'
				and event['params']['loaderId'] == result['loaderId']
			)

		try:
			async with asyncio.timeout(30):
				while not any(loaded(event) for event in self.events):
					self.events.append(json.loads(await self.socket.recv()))
		except TimeoutError as exc:
			raise TimeoutError('The experiment page did not load within 30s') from exc
		if not await self.js('window.ready?.then(() => true)'):
			raise RuntimeError('Fixture did not initialize')
		await self.call('Page.setLifecycleEventsEnabled', enabled=False)
		await self.call('Page.disable')


@asynccontextmanager
async def local_page(headless: bool):
	browser = LocalBrowser()
	try:
		ws = await asyncio.to_thread(browser.start, headless=headless, enable_webmcp=True)
		async with connect(ws, proxy=None, max_size=16 * 1024 * 1024) as socket:
			page = Page(socket)
			version = (await page.call('Browser.getVersion'))['product']
			targets = (await page.call('Target.getTargets'))['targetInfos']
			tab = next(t for t in targets if t['type'] == 'page' and t['url'] == 'about:blank')
			page.session = (await page.call('Target.attachToTarget', targetId=tab['targetId'], flatten=True))['sessionId']
			assert browser.proc is not None
			yield page, version, browser.proc.pid
	finally:
		await asyncio.to_thread(browser.stop)
