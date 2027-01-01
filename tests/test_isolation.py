def _register(client):
    return client.post(
        "/auth/register",
        json={"email": "iso@example.com", "username": "isouser", "password": "password123"},
    )


def test_database_is_isolated_first(client):
    assert _register(client).status_code == 201


def test_database_is_isolated_second(client):
    # Passes only if every test gets a fresh database; a shared database returns 400 here.
    assert _register(client).status_code == 201


def test_client_installs_db_override(client):
    from app.main import app
    from app.database import get_db

    assert get_db in app.dependency_overrides


def test_db_override_removed_after_test():
    # Runs after the tests above; fails if the fixture leaks its override.
    from app.main import app
    from app.database import get_db

    assert get_db not in app.dependency_overrides



def test_socketpair_allowed_but_application_network_blocked():
    import socket
    import pytest
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        with pytest.raises(AssertionError, match="External network"):
            sock.connect(("127.0.0.1", 1))
    left, right = socket.socketpair()
    try:
        left.sendall(b"ok")
        assert right.recv(2) == b"ok"
    finally:
        left.close()
        right.close()
