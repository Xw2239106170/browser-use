from conftest import script

import demo
from browser_use import Browser


async def test_demo_starts_a_local_browser_without_a_cdp_url(chrome_binary, monkeypatch, capsys):
	model, _ = script(
		('python', {'code': "new_tab('data:text/html,<title>Demo</title>'); title = page_info()['title']"}),
		('finish_from_repl', {'success': True, 'expression': 'title'}),
	)
	browsers = []
	prompts = []

	def make_browser(*args, **kwargs):
		browser = Browser(*args, **kwargs, executable_path=chrome_binary, headless=True)
		browsers.append(browser)
		return browser

	def read_input(prompt):
		prompts.append(prompt)
		if len(prompts) == 1:
			return 'Read the page title'
		assert capsys.readouterr().out.strip() == 'Demo'
		local = browsers[0]._local
		assert local is not None and local.proc is not None and local.proc.poll() is None
		return ''

	monkeypatch.delenv('DEMO_CDP_URL', raising=False)
	monkeypatch.setattr('builtins.input', read_input)
	monkeypatch.setattr(demo, 'Browser', make_browser)
	monkeypatch.setattr(demo, 'ChatOpenAI', lambda **_: model)

	assert await demo.main() == 0
	assert len(prompts) == 2
	assert browsers[0]._local is None
