"""Regressions for isolation, permission, and availability defects found by live attack tests."""

import threading
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.core.config import Settings
from backend.app.main import build_rag_service
from backend.app.models.domain import DocumentChunk
from backend.app.repositories.qdrant_vector_store import QdrantVectorStore
from tests.integration.test_auth_rbac import (
    _client,
    _cookie_snapshot,
    _csrf,
    _register,
    _use_cookies,
)

_PASSWORD = "member-account-long-password"


def _upload(client: TestClient, name: str, content: bytes):
    return client.post(
        "/api/v1/documents/upload", headers=_csrf(client), files={"file": (name, content)}
    )


def _member(client: TestClient, admin: dict[str, str], name: str, role: str) -> tuple[str, dict]:
    _use_cookies(client, admin)
    email = f"{name}@example.com"
    created = client.post(
        "/auth/users",
        headers=_csrf(client),
        json={"email": email, "display_name": name, "password": _PASSWORD, "role": role},
    )
    assert created.status_code == 201, created.text
    client.cookies.clear()
    login = client.post("/auth/login", data={"username": email, "password": _PASSWORD})
    assert login.status_code == 200
    return created.json()["id"], _cookie_snapshot(client)


def _visible_documents(client: TestClient, cookies: dict[str, str]) -> int:
    _use_cookies(client, cookies)
    return client.get("/api/v1/documents").json()["total_count"]


def test_replacing_a_shared_document_does_not_transfer_ownership(tmp_path: Path) -> None:
    client, _app = _client(tmp_path, with_rag=True)
    with client:
        _register(client)
        admin = _cookie_snapshot(client)
        _owner_id, owner = _member(client, admin, "owner", "EDITOR")
        editor_id, editor = _member(client, admin, "editor", "EDITOR")
        reader_id, reader = _member(client, admin, "reader", "VIEWER")

        _use_cookies(client, owner)
        assert _upload(client, "plan.txt", b"The first plan.").status_code == 200
        _use_cookies(client, editor)
        assert _upload(client, "plan.txt", b"hijack").status_code == 403

        _use_cookies(client, admin)
        permissions = "/api/v1/documents/plan.txt/permissions"
        grants = [{"user_id": editor_id, "can_edit": True}, {"user_id": reader_id}]
        granted = client.put(permissions, headers=_csrf(client), json={"permissions": grants})
        assert granted.status_code == 200

        _use_cookies(client, editor)
        assert _upload(client, "plan.txt", b"The second plan.").status_code == 200
        assert _visible_documents(client, owner) == 1
        assert _visible_documents(client, reader) == 1

        _use_cookies(client, admin)
        client.put(permissions, headers=_csrf(client), json={"permissions": []})
        assert _visible_documents(client, editor) == 0
        assert _visible_documents(client, owner) == 1


def test_grants_do_not_survive_deleting_and_recreating_a_document(tmp_path: Path) -> None:
    client, _app = _client(tmp_path, with_rag=True)
    with client:
        _register(client)
        admin = _cookie_snapshot(client)
        reader_id, reader = _member(client, admin, "reader", "VIEWER")
        _use_cookies(client, admin)
        _upload(client, "plan.txt", b"Shared plan.")
        client.put(
            "/api/v1/documents/plan.txt/permissions",
            headers=_csrf(client),
            json={"permissions": [{"user_id": reader_id}]},
        )
        assert _visible_documents(client, reader) == 1

        _use_cookies(client, admin)
        wrong_case = client.delete("/api/v1/documents/PLAN.TXT", headers=_csrf(client))
        assert wrong_case.status_code == 404
        deleted = client.delete("/api/v1/documents/plan.txt", headers=_csrf(client))
        assert deleted.status_code == 200
        assert _upload(client, "plan.txt", b"Private plan.").status_code == 200
        assert _visible_documents(client, reader) == 0


def test_upload_waiting_for_a_busy_tenant_does_not_block_the_server(tmp_path: Path) -> None:
    client, app = _client(tmp_path, with_rag=True)
    with client:
        tenant_id = _register(client)["tenant_id"]
        service = app.state.rag_service
        results: list[int] = []
        health: list[int] = []
        upload = threading.Thread(
            target=lambda: results.append(_upload(client, "a.txt", b"Some text.").status_code)
        )
        probe = threading.Thread(target=lambda: health.append(client.get("/health").status_code))
        with service.tenant_corpus_lock(tenant_id):
            upload.start()
            upload.join(timeout=1)
            assert upload.is_alive()
            probe.start()
            probe.join(timeout=5)
            responsive = list(health)
        upload.join(timeout=30)
        probe.join(timeout=30)

        assert responsive == [200]
        assert results == [200]


def test_oversized_request_bodies_are_rejected_before_authentication(tmp_path: Path) -> None:
    client, _app = _client(tmp_path)
    with client:
        body = b'{"query":"' + b"a" * (2 * 1024 * 1024) + b'"}'
        headers = {"Content-Type": "application/json"}
        assert client.post("/api/v1/ask", content=body, headers=headers).status_code == 413
        chunked = client.post("/api/v1/ask", content=iter([body]), headers=headers)
        assert chunked.status_code in {400, 413}


def test_unknown_accounts_cost_a_password_verification(tmp_path: Path, monkeypatch) -> None:
    from backend.app.services import auth_service

    verified: list[str] = []
    original = auth_service.verify_password
    monkeypatch.setattr(
        auth_service,
        "verify_password",
        lambda password_hash, password: (
            verified.append(password) or original(password_hash, password)
        ),
    )
    client, _app = _client(tmp_path)
    with client:
        response = client.post(
            "/auth/login", data={"username": "nobody@example.com", "password": "guess"}
        )
    assert response.status_code == 401
    assert verified == ["guess"]


def test_responses_do_not_disclose_absolute_server_paths(tmp_path: Path) -> None:
    client, _app = _client(tmp_path, with_rag=True)
    with client:
        _register(client)
        listed = client.get("/api/v1/documents").json()
        settings = client.get("/api/v1/settings").json()
    for value in (listed["corpus_dir"], settings["corpus_dir"], settings["qdrant_local_path"]):
        assert value
        assert not Path(value).is_absolute()
        assert tmp_path.name not in value


def test_pdf_parser_limits_are_reported_as_a_malformed_upload(tmp_path: Path, monkeypatch) -> None:
    from pypdf.errors import LimitReachedError

    def reject(*_args, **_kwargs):
        raise LimitReachedError("limit")

    monkeypatch.setattr("backend.app.api.routes.PdfReader", reject)
    client, _app = _client(tmp_path, with_rag=True)
    with client:
        _register(client)
        assert _upload(client, "bomb.pdf", b"%PDF-1.4").status_code == 400


def test_custom_default_tenant_ingests_the_directory_it_uploads_to(tmp_path: Path, monkeypatch):
    class StubEmbedder:
        tokenizer = object()
        dimension = 2

        def __init__(self, *_args) -> None: ...

    monkeypatch.setattr("backend.app.main.SentenceTransformerEmbedder", StubEmbedder)
    settings = Settings(
        _env_file=None,
        DEFAULT_TENANT_ID="acme",
        CORPUS_DIR=str(tmp_path / "docs"),
        QDRANT_LOCAL_PATH=str(tmp_path / "qdrant"),
    )
    service = build_rag_service(settings)
    try:
        for tenant in ("acme", "tenant-default", "other"):
            assert service.tenant_documents_dir(tenant) == settings.tenant_documents_dir(tenant)
    finally:
        service.vector_store.client.close()


def test_embedded_vector_store_survives_concurrent_tenants(tmp_path: Path) -> None:
    store = QdrantVectorStore(str(tmp_path / "qdrant"), "docs", 4)
    errors: list[Exception] = []

    def work(tenant: str) -> None:
        try:
            for round_number in range(6):
                version = f"{tenant}-v{round_number}"
                chunks = [
                    DocumentChunk(f"d{n}", f"{version}:{n}", "a.txt", version, f"{tenant} text", 2)
                    for n in range(60)
                ]
                store.upsert_corpus(chunks, [[1.0, 0.0, 0.0, 0.0]] * 60, version, tenant_id=tenant)
                for _ in range(10):
                    found = store.search([1.0, 0.0, 0.0, 0.0], 5, tenant)
                    assert len(found) == 5
                    assert {item.chunk.text for item in found} == {f"{tenant} text"}
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(f"tenant{n}",)) for n in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    store.client.close()

    assert errors == []
