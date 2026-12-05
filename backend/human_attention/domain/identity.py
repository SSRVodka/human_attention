from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def canonical(url):
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if ":" in host:
        host = "[" + host + "]"
    port = parts.port
    if port and (parts.scheme, port) not in [("http", 80), ("https", 443)]:
        host += ":" + str(port)
    # Preserve meaningful query values, ordering, and fragments (including gallery IDs).
    query = parts.query
    pairs = parse_qsl(query, keep_blank_values=True)
    clean = [
        (k, v)
        for k, v in pairs
        if not k.lower().startswith("utm_") and k.lower() not in ("fbclid", "gclid")
    ]
    if clean != pairs:
        query = urlencode(clean)
    return urlunsplit(
        (parts.scheme.lower(), host, parts.path or "/", query, parts.fragment)
    )
