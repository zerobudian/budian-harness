from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
import sqlite3

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.queue import QueueError, QueueRegistry
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def test_runtime_restart_preserves_payload_and_exact_cancellation(tmp_path):
    path = tmp_path / 'db.sqlite'
    store = EventStore(path)
    sid = store.create_session()['id']
    settings = Settings(data_dir=tmp_path, provider='mock', serve_ui=False)
    runtime = Runtime(store, None, settings)
    first = runtime.enqueue_message(sid, text='same', language='en', model='m', effort='high', mode='approval')
    second = runtime.enqueue_message(sid, text='same', language='zh')
    assert first.id != second.id
    assert runtime.cancel_queued(sid, second.id)
    runtime2 = Runtime(EventStore(path), None, settings)
    entries = runtime2.queue_snapshot(sid)
    assert asdict(entries[0]) == asdict(first)
    assert entries[1].id == second.id and entries[1].status == 'cancelled'
    assert not runtime2.cancel_queued(sid, second.id)
    assert runtime2.queues.get(sid).pop_next().id == first.id
    # A pop is durable even if no run was created; never replay uncertain work.
    runtime3 = Runtime(EventStore(path), None, settings)
    assert runtime3.queue_snapshot(sid)[0].status == 'sent'
    assert runtime3.queues.get(sid).peek() is None
    assert not store.all_events(sid)[-1]['type'].startswith('run.')


def test_http_queue_after_app_reconstruction(tmp_path):
    settings = Settings(data_dir=tmp_path, provider='mock', serve_ui=False)
    with TestClient(create_app(settings)) as client:
        sid = client.post('/api/sessions', json={'title': 'restart'}).json()['id']
        runtime = client.app.state.runtime
        first = runtime.enqueue_message(sid, text='same', language='en')
        second = runtime.enqueue_message(sid, text='same', language='zh')
    with TestClient(create_app(settings)) as client:
        messages = client.get(f'/api/sessions/{sid}/queue').json()['messages']
        assert [item['id'] for item in messages] == [first.id, second.id]
        assert [item['status'] for item in messages] == ['queued', 'queued']
        assert client.delete(f'/api/sessions/{sid}/queue/{second.id}').json()['cancelled']
        messages = client.get(f'/api/sessions/{sid}/queue').json()['messages']
        assert [item['status'] for item in messages] == ['queued', 'cancelled']
        assert not any(e['type'] == 'run.started' for e in client.app.state.store.all_events(sid))


def test_images_and_failed_state_survive_reopen(tmp_path):
    path = tmp_path / 'db.sqlite'
    store = EventStore(path)
    sid = store.create_session()['id']
    queue = QueueRegistry(db_path=path).get(sid)
    item = queue.enqueue('带图', images=['/tmp/一.png'], language='zh')
    assert queue.mark_failed(item.id, 'unavailable')
    restored = QueueRegistry(db_path=path).get(sid).list()[0]
    assert restored.images == ['/tmp/一.png']
    assert restored.language == 'zh'
    assert (restored.status, restored.error) == ('failed', 'unavailable')


def test_atomic_capacity_and_idempotency_across_connections(tmp_path):
    path = tmp_path / 'db.sqlite'
    store = EventStore(path)
    sid = store.create_session()['id']
    def attempt(i):
        queue = QueueRegistry(max_size=5, db_path=path).get(sid)
        try:
            return queue.enqueue(str(i)).id
        except QueueError:
            return None
    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(attempt, range(40)))
    assert sum(x is not None for x in results) == 5
    queue = QueueRegistry(max_size=5, db_path=path).get(sid)
    assert len(queue.list('queued')) == 5
    assert queue.clear() == 5
    def retry(i):
        return QueueRegistry(max_size=1, db_path=path).get(sid).enqueue('retry', dedup_key='request-1').id
    with ThreadPoolExecutor(max_workers=16) as pool:
        ids = list(pool.map(retry, range(40)))
    assert len(set(ids)) == 1
    assert len(queue.list('queued')) == 1


def test_old_database_is_migrated_without_losing_sessions(tmp_path):
    path = tmp_path / 'db.sqlite'
    store = EventStore(path)
    sid = store.create_session(title='old')['id']
    with sqlite3.connect(path) as conn:
        conn.execute('DROP TABLE queue_messages')
        conn.execute("UPDATE meta SET value='3' WHERE key='schema_version'")
    reopened = EventStore(path)
    assert reopened.get_session(sid)['title'] == 'old'
    assert QueueRegistry(db_path=path).get(sid).enqueue('new').text == 'new'
