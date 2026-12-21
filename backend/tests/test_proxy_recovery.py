from contextlib import contextmanager
from types import SimpleNamespace
from socketserver import BaseRequestHandler, ThreadingTCPServer
from threading import Thread

import httpx
import pytest

from human_attention.application import collection


@pytest.fixture(autouse=True)
def database():
    # These transport tests use a local proxy and no database.
    pass


def test_collection_recovers_after_proxy_tunnel_failure(monkeypatch):
    class Proxy(BaseRequestHandler):
        def handle(self):
            request = self.request.recv(8192)
            if request.startswith(b"CONNECT"):
                self.request.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                self.request.recv(8192)  # Close during TLS negotiation.
            else:
                self.request.sendall(
                    b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok"
                )

    clients, outcomes = [], []
    with ThreadingTCPServer(("127.0.0.1", 0), Proxy) as proxy:
        thread = Thread(target=proxy.serve_forever, daemon=True)
        thread.start()

        @contextmanager
        def client():
            with httpx.Client(
                proxy=f"http://127.0.0.1:{proxy.server_address[1]}",
                limits=httpx.Limits(max_connections=1),
                timeout=1,
            ) as h:
                clients.append(h)
                yield h

        run = SimpleNamespace(
            id=1, source=SimpleNamespace(id="rss-test", kind="rss"),
            fetch=True, cursor=None, attempts=0, staged=[],
        )
        monkeypatch.setattr(collection.sources, "client", client)
        monkeypatch.setattr(collection.store, "claim", lambda day: run)
        monkeypatch.setattr(collection.store, "publish", lambda: None)

        def finish(run, result, failure, day):
            outcomes.append(failure)
            return {}

        monkeypatch.setattr(collection.store, "finish", finish)
        url = "https://example.invalid/"

        def fetch(source, cursor, h):
            assert h.get(url).text == "ok"
            return SimpleNamespace(items=[])

        monkeypatch.setattr(collection.sources, "fetch", fetch)
        try:
            assert collection.collect_once()
            assert collection.collect_once()
            url = "http://example.invalid/"
            assert collection.collect_once()
            assert all(h.is_closed for h in clients)
            assert len(clients) == 3
            assert all(value[0].startswith("ConnectError") for value in outcomes[:2])
            assert outcomes[2] is None
            monkeypatch.setattr(collection.store, "claim", lambda day: None)
            assert not collection.collect_once()
            assert len(clients) == 3
        finally:
            proxy.shutdown()
            thread.join()
