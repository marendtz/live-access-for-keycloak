"""An app that takes the logout message but never answers must not undo Disconnect or Block."""
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

SESSIONS = 9  # each waits about 5 seconds: together longer than Keycloak's transaction limit in conftest.py


@pytest.fixture
def hanging_app():
    """Plays the app 'orders': accepts connections on its logout address and stays silent."""
    server = socket.create_server(("localhost", 8099), backlog=50)
    connections = []

    def accept():
        try:
            while True:
                connections.append(server.accept()[0])
        except OSError:
            pass  # the test is over

    threading.Thread(target=accept, daemon=True).start()
    yield connections
    server.shutdown(socket.SHUT_RDWR)
    server.close()
    for connection in connections:
        connection.close()


def test_access_ends_although_the_app_hangs(demo, boss, hanging_app):
    orders = demo.admin("clients?clientId=orders")[1][0]["id"]
    ways = {"app": ("disconnect", {"client": orders}), "everywhere": ("disconnect", {}), "block": ("block", {})}
    names = {way: demo.new_user() for way in ways}
    ids = {way: demo.admin(f"users?username={name}&exact=true")[1][0]["id"] for way, name in names.items()}
    try:
        tokens = {way: [demo.sign_in(name, "orders") for _ in range(SESSIONS)] for way, name in names.items()}

        def end(way):
            started = time.monotonic()
            path, body = ways[way]
            return demo.call(path, boss, {"user": ids[way], **body}), time.monotonic() - started

        with ThreadPoolExecutor(len(ways)) as pool:
            answers = dict(zip(ways, pool.map(end, ways)))

        for way, (answer, seconds) in answers.items():
            assert answer == (200, {"ended": SESSIONS, "untold": True}), way
            assert seconds < 35, way
            assert not any(demo.is_active(t) for t in tokens[way]), way
        assert hanging_app, "the app was never told"
        assert demo.sign_in(names["block"], "wiki") is None
        assert demo.sign_in(names["app"], "wiki") is not None
        paths = [e["resourcePath"] for e in demo.admin("admin-events?operationTypes=ACTION&max=50")[1]]
        assert all(f"users/{ids[way]}/{path}" in paths for way, (path, _) in ways.items())
    finally:
        for user in ids.values():
            demo.delete_user(user)
