"""On-demand image bytes; collection stores URLs only."""
import hashlib
import io
import os

from fastapi import HTTPException
from fastapi.responses import Response, StreamingResponse
from PIL import Image, ImageOps

from . import db, sources


def image_url(item_id, field):
    with db.connect() as c:
        row = c.execute('SELECT data FROM items WHERE id=%s', (item_id,)).fetchone()
    url = row['data'].get(field) if row else None
    if not url or not url.startswith(('https://', 'http://')):
        raise HTTPException(404, 'Image URL unavailable')
    return url


def encode_preview(body):
    with Image.open(io.BytesIO(body)) as image:
        if image.width * image.height > 20_000_000:
            raise ValueError("Thumbnail dimensions exceed 20 megapixels")
        image.load()
        mime = Image.MIME.get(image.format, 'application/octet-stream')
        output = io.BytesIO()
        frame = ImageOps.exif_transpose(image).convert('RGBA' if 'A' in image.getbands() else 'RGB')
        frame.thumbnail((1000, 1000))
        frame.save(output, format='WEBP', quality=82, method=4)
        encoded = output.getvalue()
        if len(body) <= len(encoded) and mime in ('image/jpeg', 'image/png', 'image/webp'):
            return body, mime
        return encoded, 'image/webp'


def thumbnail(item_id, retry=False):
    url = image_url(item_id, 'image')
    key = hashlib.sha256(('webp-v1:' + url).encode()).hexdigest()
    error = None
    with db.connect() as c:
        # A transaction lock shares concurrent misses across API processes.
        c.execute('SELECT pg_advisory_xact_lock(%s)', (int(key[:15], 16),))
        cached = c.execute('SELECT * FROM thumbnail_cache WHERE key=%s', (key,)).fetchone()
        if cached and cached['body'] is not None:
            c.execute('UPDATE thumbnail_cache SET accessed=clock_timestamp() WHERE key=%s', (key,))
            return Response(bytes(cached['body']), media_type=cached['mime'], headers={'ETag': key})
        if cached and not retry:
            raise HTTPException(502, cached['error'])
        try:
            with sources.client() as h:
                with h.stream('GET', url) as response:
                    response.raise_for_status()
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > 20 * 1024 * 1024:
                            raise ValueError('Thumbnail exceeds 20 MiB')
            encoded, mime = encode_preview(bytes(body))
        except Exception:
            error = 'Preview unavailable; retry or open the source.'
            c.execute('INSERT INTO thumbnail_cache(key,error) VALUES(%s,%s) ON CONFLICT(key) DO UPDATE SET error=EXCLUDED.error', (key, error))
        else:
            budget = max(1, int(os.getenv('THUMBNAIL_CACHE_BYTES', str(1024**3))))
            c.execute('SELECT pg_advisory_xact_lock(730511)')
            if len(encoded) <= budget:
                c.execute('INSERT INTO thumbnail_cache(key,body,mime) VALUES(%s,%s,%s) ON CONFLICT(key) DO UPDATE SET body=EXCLUDED.body,mime=EXCLUDED.mime,error=NULL,accessed=clock_timestamp()', (key, encoded, mime))
            # Keep newest entries whose cumulative byte size fits the budget.
            c.execute('''DELETE FROM thumbnail_cache WHERE key IN (
              SELECT key FROM (SELECT key,sum(octet_length(body)) OVER (ORDER BY accessed DESC,key) AS total
              FROM thumbnail_cache WHERE body IS NOT NULL) ranked WHERE total>%s)''', (budget,))
    if error:
        raise HTTPException(502, error)
    return Response(encoded, media_type=mime, headers={'ETag': key})


def original(item_id):
    url = image_url(item_id, 'original')
    h = sources.client()
    try:
        response = h.send(h.build_request('GET', url), stream=True)
        response.raise_for_status()
        mime = response.headers.get('content-type', '').split(';')[0]
        if not mime.startswith('image/'):
            raise ValueError('Original URL returned non-image content')
    except Exception:
        h.close()
        raise HTTPException(502, 'Original image unavailable')
    extension = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp', 'image/gif': 'gif', 'image/avif': 'avif'}.get(mime, 'image')
    filename = 'timeline-' + hashlib.sha256(item_id.encode()).hexdigest()[:12] + '.' + extension
    def chunks():
        try:
            yield from response.iter_bytes()
        finally:
            response.close()
            h.close()
    headers = {'Content-Disposition': f'attachment; filename="{filename}"'}
    if response.headers.get('content-length') and not response.headers.get('content-encoding'):
        headers['Content-Length'] = response.headers['content-length']
    return StreamingResponse(chunks(), media_type=mime, headers=headers)
