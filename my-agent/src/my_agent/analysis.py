"""One row per run, kept separate from page and server ground truth for the agent."""

import csv
from pathlib import Path


def summarize(record: dict) -> dict:
	row = {
		key: record.get(key)
		for key in (
			'run_id',
			'start_url',
			'final_url',
			'success_source',
			'policy',
			'provider',
			'model',
			'browser',
			'headless',
			'observation',
			'executor',
			'status',
			'success',
			'model_success',
			'error',
		)
	}
	trace = record['trace']
	actions = [event for event in trace if event['kind'] == 'act']
	observations = [event for event in trace if event['kind'] == 'observe']
	events = (record.get('page') or {}).get('events', [])
	row.update(
		actions=len(actions),
		observations=len(observations),
		observe_ms=sum(event['elapsed_ms'] for event in observations),
		model_ms=sum(step['model_ms'] for step in record.get('decisions', [])),
		execute_ms=sum(event['elapsed_ms'] for event in actions),
		wait_ms=sum(event.get('wait_ms', 0) for event in actions),
		page_events=len(events) if 'page' in record else None,
		input_events=sum(event['type'] == 'input' for event in events) if 'page' in record else None,
		submissions=sum(request['method'] == 'POST' for request in record['requests']) if 'requests' in record else None,
	)
	return row


def write_summary(path: Path, rows: list[dict]):
	with path.open('x', encoding='utf-8-sig', newline='') as file:
		writer = csv.DictWriter(file, fieldnames=rows[0])
		writer.writeheader()
		writer.writerows(rows)
