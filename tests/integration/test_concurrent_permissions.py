"""The /ask route re-reads permissions from the database when they change mid-generation."""

from collections.abc import Callable, Sequence
from pathlib import Path

from sqlalchemy import delete

from backend.app.models.auth import DocumentPermission
from backend.app.models.domain import AnswerResult, RetrievedChunk
from backend.app.services.answer_provider import (
    ExtractiveAnswerProvider,
    ProviderOutputTruncatedError,
)
from backend.app.services.rag_service import ConcurrentUpdateError
from tests.integration.test_auth_rbac import (
    _client,
    _cookie_snapshot,
    _csrf,
    _register,
    _use_cookies,
)


class HookedProvider:
    name = "hooked"

    def __init__(self) -> None:
        self.inner = ExtractiveAnswerProvider()
        self.hook: Callable[[], None] | None = None
        self.calls = 0

    def generate(self, query: str, chunks: Sequence[RetrievedChunk]) -> AnswerResult | None:
        self.calls += 1
        if self.hook is not None:
            hook, self.hook = self.hook, None
            hook()
        return self.inner.generate(query, chunks)


def _editor_with_alpha_access(client) -> tuple[dict[str, str], dict[str, str], str]:
    _register(client)
    admin_cookies = _cookie_snapshot(client)
    upload = client.post(
        "/api/v1/documents/upload",
        headers=_csrf(client),
        files={"file": ("alpha.txt", b"The alpha record describes a private green orchard.")},
    )
    assert upload.status_code == 200, upload.text
    assert client.post("/api/v1/ingest", headers=_csrf(client)).status_code == 200
    editor = client.post(
        "/auth/users",
        headers=_csrf(client),
        json={
            "email": "editor@example.com",
            "display_name": "Editor",
            "password": "editor-account-long-password",
            "role": "EDITOR",
        },
    )
    assert editor.status_code == 201, editor.text
    editor_id = editor.json()["id"]
    grant = client.put(
        "/api/v1/documents/alpha.txt/permissions",
        headers=_csrf(client),
        json={"permissions": [{"user_id": editor_id, "can_read": True}]},
    )
    assert grant.status_code == 200, grant.text
    login = client.post(
        "/auth/login",
        data={"username": "editor@example.com", "password": "editor-account-long-password"},
    )
    assert login.status_code == 200
    return admin_cookies, _cookie_snapshot(client), editor_id


def test_permission_revoked_during_generation_is_not_returned(tmp_path: Path) -> None:
    client, app = _client(tmp_path, with_rag=True)
    with client:
        service = app.state.rag_service
        provider = HookedProvider()
        service.answer_provider = provider
        _admin, editor_cookies, editor_id = _editor_with_alpha_access(client)
        tenant_id = client.get("/auth/me").json()["tenant_id"]

        def revoke() -> None:
            # Exactly what PUT .../permissions does: commit, then invalidate the cache.
            with app.state.db_session_factory() as session:
                session.execute(
                    delete(DocumentPermission).where(DocumentPermission.user_id == editor_id)
                )
                session.commit()
            service.invalidate_cache(tenant_id)

        provider.hook = revoke
        _use_cookies(client, editor_cookies)
        response = client.post(
            "/api/v1/ask", headers=_csrf(client), json={"query": "Describe the orchard"}
        )

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "insufficient_evidence"
        assert "orchard" not in body["answer"]
        assert body["citations"] == []
        assert provider.calls == 1  # the retry found no permitted documents to generate from


def test_repeated_concurrent_changes_return_a_retryable_503(tmp_path: Path) -> None:
    client, app = _client(tmp_path, with_rag=True)
    with client:
        _register(client)
        service = app.state.rag_service

        def always_conflicting(*_args, **_kwargs):
            raise ConcurrentUpdateError("changed")

        service.ask = always_conflicting
        response = client.post(
            "/api/v1/ask", headers=_csrf(client), json={"query": "Describe the orchard"}
        )

        assert response.status_code == 503
        assert response.headers["Retry-After"] == "1"
        assert "retry" in response.json()["detail"].lower()


def test_cut_off_answer_returns_a_clear_502(tmp_path: Path) -> None:
    client, app = _client(tmp_path, with_rag=True)
    with client:
        _register(client)
        service = app.state.rag_service

        def cut_off(*_args, **_kwargs):
            raise ProviderOutputTruncatedError("cut off")

        service.ask = cut_off
        response = client.post(
            "/api/v1/ask", headers=_csrf(client), json={"query": "Describe the orchard"}
        )

        assert response.status_code == 502
        assert "output-token limit" in response.json()["detail"]
