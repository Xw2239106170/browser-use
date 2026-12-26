import asyncio
import ctypes
import sys
from ctypes import wintypes
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .page import Page

Backend = Literal['cdp', 'pyautogui']


class Action(BaseModel):
	"""Use CSS viewport pixels for click, signed wheel notches for scroll (positive down)."""

	model_config = ConfigDict(extra='forbid', strict=True)
	kind: Literal['click', 'type_text', 'press_key', 'scroll']
	x: int | None = Field(default=None, ge=0)
	y: int | None = Field(default=None, ge=0)
	text: str | None = Field(default=None, min_length=1, max_length=500, pattern=r'^[^\x00-\x1f\x7f]+$')
	key: Literal['Tab', 'Enter', 'Backspace', 'ArrowUp', 'ArrowDown', 'Escape'] | None = None
	amount: int | None = Field(default=None, ge=-10, le=10)

	@model_validator(mode='after')
	def check_fields(self):
		required = {'click': {'x', 'y'}, 'type_text': {'text'}, 'press_key': {'key'}, 'scroll': {'amount'}}
		if self.model_dump(exclude_none=True).keys() - {'kind'} != required[self.kind] or self.amount == 0:
			raise ValueError(f'Unexpected or missing fields for {self.kind}')
		return self


class CDPExecutor:
	def __init__(self, page: Page):
		self.page = page

	async def execute(self, action: Action):
		match action.kind:
			case 'click':
				for event in ('mousePressed', 'mouseReleased'):
					await self.page.call(
						'Input.dispatchMouseEvent', type=event, x=action.x, y=action.y, button='left', clickCount=1
					)
			case 'type_text':
				await self.page.call('Input.insertText', text=action.text)
			case 'press_key':
				assert action.key
				code = {'Enter': 13, 'Tab': 9, 'Backspace': 8, 'ArrowUp': 38, 'ArrowDown': 40, 'Escape': 27}[action.key]
				key = dict(key=action.key, code=action.key, windowsVirtualKeyCode=code)
				await self.page.call('Input.dispatchKeyEvent', type='keyDown', text='\r' if action.key == 'Enter' else '', **key)
				await self.page.call('Input.dispatchKeyEvent', type='keyUp', **key)
			case 'scroll':
				assert action.amount
				await self.page.call(
					'Input.dispatchMouseEvent', type='mouseWheel', x=1, y=1, deltaX=0, deltaY=120 * action.amount
				)


def screen_point(x: int, y: int, viewport: tuple[int, int], rect: tuple[int, int, int, int]) -> tuple[int, int]:
	left, top, right, bottom = rect
	width, height = viewport
	sx, sy = (right - left) / width, (bottom - top) / height
	if min(sx, sy) <= 0 or abs(sx - sy) > 0.02:
		raise RuntimeError('Viewport changed; repeat with a stable window and zoom')
	return left + int(x * sx), top + int(y * sy)


class DesktopExecutor:
	"""The foreground Chrome render widget supplies the physical viewport origin and size on Windows."""

	def __init__(self, pid: int, viewport: tuple[int, int], *, fixture: bool = True):
		if sys.platform != 'win32':
			raise RuntimeError('PyAutoGUI viewport calibration requires Windows')
		import pyautogui

		self.gui = pyautogui
		self.pid = pid
		self.viewport = viewport
		self.fixture = fixture

	async def wait_for_focus(self):
		"""Allow a newly launched window to receive focus before the trial starts."""
		for attempt in range(80):
			try:
				self._foreground()
				return
			except RuntimeError:
				if attempt == 4:
					print('请在 15 秒内将本次实验打开的浏览器窗口切换到前台。', flush=True)
				await asyncio.sleep(0.2)
		raise RuntimeError('Experiment browser did not receive foreground focus within 16 seconds')

	def _foreground(self):
		user = ctypes.windll.user32
		user.GetForegroundWindow.restype = wintypes.HWND
		window = wintypes.HWND(user.GetForegroundWindow())
		pid = wintypes.DWORD()
		user.GetWindowThreadProcessId(window, ctypes.byref(pid))
		title = ctypes.create_unicode_buffer(512)
		user.GetWindowTextW(window, title, len(title))
		if pid.value != self.pid or (self.fixture and not title.value.startswith('Input lab')):
			raise RuntimeError('Experiment tab lost foreground focus')
		return window

	def _viewport_rect(self):
		user = ctypes.windll.user32
		rects = []

		@ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
		def visit(handle, _):
			window = wintypes.HWND(handle)
			name = ctypes.create_unicode_buffer(128)
			user.GetClassNameW(window, name, len(name))
			if name.value == 'Chrome_RenderWidgetHostHWND' and user.IsWindowVisible(window):
				rect = wintypes.RECT()
				if user.GetWindowRect(window, ctypes.byref(rect)):
					rects.append((rect.left, rect.top, rect.right, rect.bottom))
			return True

		user.EnumChildWindows(self._foreground(), visit, 0)
		if len(rects) != 1:
			raise RuntimeError('Expected a single visible Chromium viewport')
		return rects[0]

	def _point(self, x: int, y: int):
		point = screen_point(x, y, self.viewport, self._viewport_rect())
		if not self.gui.onScreen(*point):
			raise RuntimeError('Use the primary screen for this experiment')
		return point

	async def execute(self, action: Action):
		self._foreground()
		match action.kind:
			case 'click':
				assert action.x is not None and action.y is not None
				self.gui.click(*self._point(action.x, action.y))
			case 'type_text':
				assert action.text
				for char in action.text:
					self._foreground()
					self.gui.write(char, _pause=False)
			case 'press_key':
				assert action.key
				key = {'ArrowUp': 'up', 'ArrowDown': 'down', 'Escape': 'esc'}.get(action.key, action.key.lower())
				self.gui.press(key)
			case 'scroll':
				assert action.amount
				self.gui.scroll(-action.amount, *self._point(1, 1))
