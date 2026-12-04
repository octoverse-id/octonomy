from __future__ import annotations

import time

import pytest
from django.db import (
    InterfaceError,
    OperationalError,
    close_old_connections,
    connection,
    connections,
)
from django.test.utils import CaptureQueriesContext


def test_live_health_does_not_require_auth(client):
    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.django_db
def test_ready_answers_ok_when_the_database_is_reachable(client):
    response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.django_db
def test_ready_round_trips_to_the_database_on_a_reused_connection(client):
    # #177: CONN_MAX_AGE keeps the connection open between requests, and the probe used to
    # only open a cursor on it, which never reaches the server. The second probe below runs
    # on the connection the first one left open, and must still send a query.
    client.get("/health/ready")

    with CaptureQueriesContext(connection) as queries:
        response = client.get("/health/ready")

    assert response.status_code == 200
    assert [query["sql"] for query in queries.captured_queries] == ["SELECT 1"]


@pytest.mark.django_db
@pytest.mark.parametrize("error", [OperationalError, InterfaceError])
def test_ready_answers_503_on_any_database_error(client, monkeypatch, error):
    # A dead reused connection can raise InterfaceError, which is not a DatabaseError
    # subclass — catching only OperationalError or DatabaseError would turn it into a 500.
    def unreachable(*args, **kwargs):
        raise error("the database went away")

    monkeypatch.setattr(connections["default"], "cursor", unreachable)

    response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


def _terminate_backend(pid):
    """Kill one PostgreSQL backend from a separate connection, and wait for it to exit."""
    killer = connections.create_connection("default")
    try:
        with killer.cursor() as cursor:
            cursor.execute("SELECT pg_terminate_backend(%s)", [pid])
            # pg_terminate_backend only signals the backend. Wait until it is gone so the
            # next probe deterministically meets a dead connection.
            for _ in range(50):
                cursor.execute("SELECT 1 FROM pg_stat_activity WHERE pid = %s", [pid])
                if cursor.fetchone() is None:
                    return
                time.sleep(0.1)
        raise AssertionError(f"PostgreSQL backend {pid} did not exit")
    finally:
        killer.close()


# transaction=True: the test must own a plain autocommit connection. Under the default
# per-test transaction, killing the backend would also destroy the rollback that cleans up.
@pytest.mark.django_db(transaction=True)
def test_ready_answers_503_on_the_first_probe_after_the_database_goes_away(client):
    if connection.vendor != "postgresql":
        pytest.skip("terminates a real PostgreSQL backend")

    # The first probe opens the persistent connection, as a long-running worker would have.
    assert client.get("/health/ready").status_code == 200
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_backend_pid()")
        (pid,) = cursor.fetchone()

    _terminate_backend(pid)
    try:
        response = client.get("/health/ready")
        assert response.status_code == 503
        assert response.json() == {"status": "unavailable"}

        # Readiness must recover on its own once the database is reachable again. In
        # production Django's request cycle discards the errored connection; the test
        # client skips that cleanup between requests, so run it here.
        close_old_connections()
        response = client.get("/health/ready")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}
    finally:
        # If an assertion above fails, the killed connection may still be the thread's
        # connection. Drop it so teardown's flush, and every later test, reconnects
        # instead of failing on it.
        connection.close()
