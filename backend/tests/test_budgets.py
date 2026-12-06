from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from fastapi.testclient import TestClient

from human_attention.api import app
from human_attention.adapters import sources
from human_attention.application import collection
from human_attention.domain.budgets import distribute
from human_attention.domain.contracts import ContentItem, FetchResult
from human_attention.persistence import database as db


def setup(client):
    client.put('/providers/rss', json={'enabled': True})
    ids = [client.post('/subscriptions', json={
        'kind': 'rss', 'name': name, 'url': f'https://{name}.example/feed'
    }).json()['id'] for name in ('a', 'b')]
    with db.connect() as c:
        c.execute("UPDATE sources SET config=jsonb_set(config,'{enabled}','false') WHERE kind<>'rss'")
    return ids


def settings(client):
    return next(r for r in client.get('/status').json()['collection']['providers'] if r['kind'] == 'rss')


def save(client, daily, manual, weights, revision=None):
    return client.put('/collection-settings/rss', json={
        'revision': revision or settings(client)['revision'],
        'daily_limit': daily, 'manual_batch': manual, 'weights': weights,
    })


def pages(source, cursor, h):
    start = (cursor or {}).get('offset', 0)
    return FetchResult([
        ContentItem(id=f'{source.id}:{n}', source=source.id, kind='article',
                    title=str(n), url=f'https://{source.id}.example/{n}')
        for n in range(start, start + 40)
    ], {'offset': start + 40}, False)


def drain():
    for _ in range(30):
        if not collection.collect_once(None):
            return
    raise AssertionError('Collection did not terminate')


def count(request):
    return sum(r['collected'] for r in collection.results(request)['sources'])


def test_shared_daily_slots_manual_independence_restart_and_new_day(monkeypatch):
    client = TestClient(app)
    a, b = setup(client)
    assert save(client, 10, 4, {a: 3, b: 1}).status_code == 200
    monkeypatch.setenv('COLLECTION_TIMES', '08:00,18:00')
    monkeypatch.setattr(sources, 'fetch', pages)
    day = collection.today()
    collection.authorize('morning', 'scheduled', day, slot='08:00')
    drain()
    assert count('morning') == 5
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda _: collection.authorize('manual', 'manual', day), range(3)))
    drain()
    assert count('manual') == 4 and settings(client)['scheduled_used'] == 5
    db.initialize()
    collection.authorize('evening', 'scheduled', day, slot='18:00')
    drain()
    assert count('evening') == 5 and settings(client)['scheduled_used'] == 10
    collection.authorize('another-manual', 'manual', day)
    drain()
    assert count('another-manual') == 4 and settings(client)['scheduled_used'] == 10
    collection.authorize('duplicate-slot', 'scheduled', day, slot='18:00')
    drain()
    assert count('duplicate-slot') == 0
    collection.authorize('next-day', 'scheduled', day + timedelta(days=1), slot='08:00')
    assert sum(r['budget'] for r in collection.results('next-day')['sources']) == 5


def test_empty_subscription_redistributes_and_snapshot_survives_edit(monkeypatch):
    client = TestClient(app)
    a, b = setup(client)
    save(client, 6, 6, {a: 100, b: 1})
    monkeypatch.setattr(sources, 'fetch', lambda source, cursor, h:
                        FetchResult([], None, True) if source.id == a else pages(source, cursor, h))
    collection.authorize('run', 'manual', collection.today())
    save(client, 1, 1, {a: 1, b: 100})
    drain()
    assert count('run') == 6
    own = {r['source']: r for r in collection.results('run')['sources']}
    assert own[a]['collected'] == 0 and own[b]['collected'] == 6
    assert own[a]['calls'] == own[b]['calls'] == 1
    collection.authorize('next', 'manual', collection.today())
    drain()
    assert count('next') == 1


def test_client_conflicts_initial_defaults_and_weight_validation(monkeypatch):
    first, second = TestClient(app), TestClient(app)
    a, b = setup(first)
    revision = settings(second)['revision']
    assert save(first, 200, 20, {a: 3, b: 1}, revision).status_code == 200
    assert save(second, 1, 1, {a: 1}, revision).status_code == 409
    assert save(first, 200, 20, {a: 0}).status_code == 422
    monkeypatch.setenv('INITIAL_DAILY_PROVIDER_LIMIT', '999')
    monkeypatch.setenv('INITIAL_SUBSCRIPTION_WEIGHT', '99')
    db.initialize()
    row = settings(second)
    assert row['daily_limit'] == 200 and row['weights'] == {a: 3, b: 1}
    assert row['default_weight'] == 1
    with db.connect() as c:
        c.execute("UPDATE sources SET config=jsonb_set(config,'{enabled}','false') WHERE id=%s", (a,))
    collection.authorize('disabled', 'manual', collection.today())
    runs = collection.results('disabled')['sources']
    assert len(runs) == 1 and runs[0]['source'] == b and runs[0]['budget'] == 20


def test_unused_slots_carry_forward_and_lowered_limit_stops_collection(monkeypatch):
    client = TestClient(app)
    a, b = setup(client)
    save(client, 11, 2, {a: 1, b: 1})
    monkeypatch.setenv('COLLECTION_TIMES', '08:00,12:00,18:00')
    monkeypatch.setattr(sources, 'fetch', pages)
    # The first scheduled point was missed; no extra run is created.
    collection.authorize('noon', 'scheduled', collection.today(), slot='12:00')
    drain()
    assert count('noon') == 7
    save(client, 5, 2, {a: 1, b: 1})
    collection.authorize('evening', 'scheduled', collection.today(), slot='18:00')
    drain()
    assert count('evening') == 0 and settings(client)['scheduled_used'] == 7


def test_weighted_integer_shares_and_small_run_fairness():
    assert distribute(200, {'a': 3, 'b': 2, 'c': 1}) == {'a': 100, 'b': 67, 'c': 33}
    spent = dict.fromkeys(('a', 'b', 'c'), 0)
    for _ in range(6):
        for key, value in distribute(1, dict.fromkeys(spent, 1), spent).items():
            spent[key] += value
    assert set(spent.values()) == {2}
