"""A fresh loopback page and server-side success criterion for each trial."""

import json
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from time import time_ns

# Digits are stable across the English and Chinese input methods used in this lab.
CODE = '583104'
TASK = f'Enter {CODE} in the single text field and submit the form once. The form accepts Enter.'

PAGE = """<!doctype html>
<html lang="en" translate="no"><head><meta charset="utf-8"><meta name="google" content="notranslate"><title>Input lab</title>
<link rel="icon" href="data:,">
<style>
body {margin: 40px; font: 18px system-ui; color: #162b3a}
input,button {display:block; font:inherit; padding:10px; margin:12px 0}
input {width:280px} button {background:#145746;color:white;border:0}
</style></head>
<body>
<main><h1>Input lab</h1>
<form toolname="submit_code" tooldescription="Enter the code in the first field and press Enter">
<label for="code">Code</label>
<input id="code" name="code" inputmode="numeric" required autocomplete="off">
<button type="submit">Submit</button></form>
<output role="status">Ready</output></main>
<script>
window.trialEvents = [];
for (const type of ['pointermove','pointerdown','pointerup','click','keydown','keyup','input','focus','wheel','submit']) {
  document.addEventListener(type, e => trialEvents.push({
    type, t: e.timeStamp, target:e.target.id || e.target.tagName,
    key:e.key, x:e.clientX, y:e.clientY, deltaY:e.deltaY, trusted:e.isTrusted
  }), true);
}
const form = document.querySelector('form');
form.addEventListener('submit', async e => {
  e.preventDefault();
  const reply = await fetch('/api/submit', {method:'POST', body:form.elements.code.value});
  const {status} = await reply.json();
  document.querySelector('output').textContent = status;
  document.title = 'Input lab - ' + status;
  form.setAttribute('tooldescription', 'Code submission status: ' + status);
});
window.ready = fetch('/api/task').then(r => r.json());
</script></body></html>"""


@contextmanager
def fixture():
	requests = []

	class Handler(BaseHTTPRequestHandler):
		def log_message(self, format, *args):
			pass

		def reply(self, body: str, mime: str):
			data = body.encode()
			self.send_response(200)
			self.send_header('Content-Type', mime + '; charset=utf-8')
			self.send_header('Cache-Control', 'no-store')
			self.send_header('Content-Length', str(len(data)))
			self.end_headers()
			self.wfile.write(data)

		def do_GET(self):
			requests.append(dict(t_ns=time_ns(), method='GET', path=self.path))
			if self.path == '/':
				self.reply(PAGE, 'text/html')
			elif self.path == '/api/task':
				self.reply(json.dumps({'field': 'code', 'submit': 'Enter', 'status': 'Ready'}), 'application/json')
			else:
				self.send_error(404)

		def do_POST(self):
			if self.path != '/api/submit':
				self.send_error(404)
				return
			length = int(self.headers.get('Content-Length', '0'))
			valid = self.rfile.read(min(length, 256)) == CODE.encode()
			requests.append(dict(t_ns=time_ns(), method='POST', path=self.path, valid=valid))
			self.reply(json.dumps({'status': 'Accepted' if valid else 'Rejected'}), 'application/json')

	with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
		thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
		thread.start()
		try:
			yield f'http://127.0.0.1:{server.server_port}/', requests
		finally:
			server.shutdown()
			thread.join()
