"""Only recorded scheduled/manual runs can admit content or contact a source."""
import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from . import db, models, sources


def config():
    times = sorted(set(t.strip() for t in os.getenv('COLLECTION_TIMES', '').split(',') if t.strip()))
    for value in times:
        datetime.strptime(value, '%H:%M')
    return {'timezone': os.getenv('COLLECTION_TIMEZONE', 'Asia/Shanghai'), 'times': times,
            'daily_limit': int(os.getenv('DAILY_SOURCE_LIMIT', '100')),
            'manual_batch': int(os.getenv('MANUAL_SOURCE_BATCH', '10'))}


def today(now=None):
    return (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(config()['timezone'])).date()


def authorize(request, kind, day):
    settings = config()
    with db.connect() as c:
        c.execute('SELECT pg_advisory_xact_lock(730510)')
        if not c.execute('INSERT INTO collection_requests VALUES(%s,%s,%s) ON CONFLICT DO NOTHING RETURNING request',
                         (request, kind, day)).fetchone():
            return
        for source in c.execute("SELECT id FROM sources WHERE (config->>'enabled')::boolean").fetchall():
            name = 'DAILY_SOURCE_LIMIT' if kind == 'scheduled' else 'MANUAL_SOURCE_BATCH'
            budget = max(0, int(os.getenv(f'{name}_{source["id"].upper()}', str(settings['daily_limit' if kind == 'scheduled' else 'manual_batch']))))
            c.execute('''INSERT INTO collection_runs(request,source,day,kind,budget)
              VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING''', (request, source['id'], day, kind, budget))


def schedule(previous, now):
    # Observe crossings only while running; startup never catches up missed slots.
    settings = config()
    zone = ZoneInfo(settings['timezone'])
    minute = previous.astimezone(timezone.utc).replace(second=0, microsecond=0) + timedelta(minutes=1)
    while minute <= now:
        local = minute.astimezone(zone)
        if local.strftime('%H:%M') in settings['times']:
            authorize(f'scheduled:{local.date()}:{local:%H:%M}', 'scheduled', local.date())
        minute += timedelta(minutes=1)


def collect_once(h):
    from .worker import retry
    with db.connect() as c:
        c.execute('SELECT pg_advisory_xact_lock(730510)')
        day = today()
        c.execute("UPDATE collection_runs SET state='expired' WHERE state='pending' AND day<>%s", (day,))
        c.execute("""UPDATE collection_runs r SET state='skipped' FROM sources s
          WHERE r.source=s.id AND r.state='pending' AND NOT (s.config->>'enabled')::boolean""")
        run = c.execute('''SELECT r.*,s.config,s.version,s.device FROM collection_runs r JOIN sources s ON s.id=r.source
          WHERE r.state='pending' AND r.due<=now() AND (s.config->>'enabled')::boolean
          ORDER BY r.id FOR UPDATE OF r SKIP LOCKED LIMIT 1''').fetchone()
        if not run:
            return False
        source = run['source']
        max_calls = max(1, int(os.getenv('IMAGE_RUN_REQUEST_LIMIT', '10'))) if source == 'wallpaper' else 5
        left = run['budget'] - run['collected']
        if run['kind'] == 'scheduled':
            used = c.execute("SELECT coalesce(sum(collected),0) n FROM collection_runs WHERE source=%s AND day=%s AND kind='scheduled'", (source, day)).fetchone()['n']
            left = min(left, run['budget'] - used)
        if left <= 0:
            c.execute("UPDATE collection_runs SET state='complete' WHERE id=%s", (run['id'],))
            return True
        c.execute('INSERT INTO source_buffers(source) VALUES(%s) ON CONFLICT DO NOTHING', (source,))
        buffer = c.execute('SELECT * FROM source_buffers WHERE source=%s FOR UPDATE', (source,)).fetchone()
        if buffer['exhausted'] and not buffer['staged'] and run['calls'] == 0:
            buffer['cursor'], buffer['exhausted'] = None, False
        staged = buffer['staged']
        if not staged and not buffer['exhausted'] and run['calls'] < max_calls:
            c.execute('UPDATE collection_runs SET calls=calls+1 WHERE id=%s', (run['id'],))
            try:
                staged, cursor, exhausted = sources.fetch(source, 'random' if source == 'wallpaper' else 'history', run['config'], buffer['cursor'], run['device'], h)
            except Exception as exc:
                error, delay = retry(exc, run['attempts'])
                c.execute("UPDATE collection_runs SET attempts=attempts+1,state=%s,error=%s,due=now()+%s*interval '1 second' WHERE id=%s",
                          ('failed' if run['calls'] >= max_calls - 1 else 'pending', error, delay, run['id']))
                c.execute('UPDATE sources SET error=%s WHERE id=%s', (error, source))
                return True
            buffer['exhausted'] = exhausted
            c.execute('UPDATE source_buffers SET cursor=%s,exhausted=%s WHERE source=%s', (Jsonb(cursor), exhausted, source))
            c.execute('UPDATE sources SET success=now(),error=NULL WHERE id=%s', (source,))
        if today() != day:
            c.execute('UPDATE source_buffers SET staged=%s WHERE source=%s', (Jsonb(staged), source))
            c.execute("UPDATE collection_runs SET state='expired' WHERE id=%s", (run['id'],))
            return True
        added = 0
        while staged and added < left:
            row = staged.pop(0)
            if source == 'wallpaper' and not sources.image_allowed(row.get('image_provider', ''), row.get('image', '')):
                continue
            inserted = c.execute('''INSERT INTO items(id,source,url,data,hash,profile,published,discovery,collection_day,admitted,batch)
              VALUES(%s,%s,%s,%s,%s,%s,%s,true,%s,now(),%s) ON CONFLICT(url) DO UPDATE SET
              data=jsonb_set(EXCLUDED.data,'{id}',to_jsonb(items.id)),hash=EXCLUDED.hash,profile=EXCLUDED.profile,
              fetched=now(),published=EXCLUDED.published RETURNING (xmax=0) inserted''',
              (row['id'], source, row['url'], Jsonb(row), sources.content_hash(row), run['version'], row.get('published'), day, run['id'])).fetchone()
            added += inserted['inserted']
        c.execute('UPDATE source_buffers SET staged=%s WHERE source=%s', (Jsonb(staged), source))
        calls = c.execute('SELECT calls FROM collection_runs WHERE id=%s', (run['id'],)).fetchone()['calls']
        state = 'complete' if added == left else ('exhausted' if not staged and (buffer['exhausted'] or calls >= max_calls) else 'pending')
        c.execute('UPDATE collection_runs SET collected=collected+%s,state=%s,error=NULL WHERE id=%s', (added, state, run['id']))
    return True


def results(request):
    model = models.identity()
    with db.connect() as c:
        rows = c.execute('SELECT * FROM collection_runs WHERE request=%s ORDER BY source', (request,)).fetchall()
        for row in rows:
            counts = c.execute('''SELECT
              count(*) FILTER(WHERE %s<>'off' AND i.data->>'kind'<>'image' AND e.result IS NULL) pending,
              count(*) FILTER(WHERE %s<>'off' AND i.data->>'kind'<>'image' AND (e.result->>'relevance')::float<%s) filtered
              FROM items i LEFT JOIN evaluations e ON e.item=i.id AND e.hash=i.hash AND e.profile=i.profile AND e.model=%s
              WHERE i.batch=%s''', (model, model, float(os.getenv('AI_THRESHOLD', '.5')), model, row['id'])).fetchone()
            row.update(counts)
        return {'request_id': request, 'sources': rows, 'done': all(r['state'] != 'pending' for r in rows)}
