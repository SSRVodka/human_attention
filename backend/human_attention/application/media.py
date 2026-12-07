import hashlib
import io
import httpx
from PIL import Image, ImageOps
from ..adapters import sources
from ..domain.contracts import ApplicationError
from ..persistence import media as store


def encode_preview(body):
    with Image.open(io.BytesIO(body)) as image:
        if image.width * image.height > 20_000_000:
            raise ValueError("Thumbnail dimensions exceed 20 megapixels")
        image.load()
        mime = Image.MIME.get(image.format, "application/octet-stream")
        output = io.BytesIO()
        frame = ImageOps.exif_transpose(image).convert(
            "RGBA" if "A" in image.getbands() else "RGB"
        )
        frame.thumbnail((1000, 1000))
        frame.save(output, format="WEBP", quality=82, method=4)
        encoded = output.getvalue()
        if len(body) <= len(encoded) and mime in (
            "image/jpeg",
            "image/png",
            "image/webp",
        ):
            return body, mime
        return encoded, "image/webp"


def thumbnail(item_id, retry=False):
    url = store.image_url(item_id, "image")
    key = hashlib.sha256(("webp-v1:" + url).encode()).hexdigest()
    with store.lock(key):
        cached = store.get(key)
        if cached and cached["body"] is not None:
            return bytes(cached["body"]), cached["mime"], key
        if cached and not retry:
            raise ApplicationError(502, cached["error"])
        try:
            with sources.client() as h:
                with h.stream("GET", url) as response:
                    response.raise_for_status()
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > 20 * 1024 * 1024:
                            raise ValueError("Thumbnail exceeds 20 MiB")
            encoded, mime = encode_preview(bytes(body))
        except Exception as exc:
            if (
                isinstance(exc, httpx.HTTPStatusError)
                and exc.response.status_code in (401, 403)
                and store.omit_news_preview(item_id)
            ):
                raise ApplicationError(404, "Image URL unavailable") from exc
            error = "Preview unavailable; retry or open the source."
            store.save(key, error=error)
            raise ApplicationError(502, error)
        store.save(key, encoded, mime)
        return encoded, mime, key


def original(item_id):
    url = store.image_url(item_id, "original")
    h = sources.client()
    try:
        response = h.send(h.build_request("GET", url), stream=True)
        response.raise_for_status()
        mime = response.headers.get("content-type", "").split(";")[0]
        if not mime.startswith("image/"):
            raise ValueError("Original URL returned non-image content")
    except Exception:
        h.close()
        raise ApplicationError(502, "Original image unavailable")
    extension = {
        "image/jpeg": "jpg",
        "image/png": "png",
        "image/webp": "webp",
        "image/gif": "gif",
        "image/avif": "avif",
    }.get(mime, "image")
    filename = (
        "timeline-"
        + hashlib.sha256(item_id.encode()).hexdigest()[:12]
        + "."
        + extension
    )

    def chunks():
        try:
            yield from response.iter_bytes()
        finally:
            response.close()
            h.close()

    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    if response.headers.get("content-length") and not response.headers.get(
        "content-encoding"
    ):
        headers["Content-Length"] = response.headers["content-length"]
    return chunks(), mime, headers
