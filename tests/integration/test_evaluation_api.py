import json
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from backend.app.core.config import Settings
from backend.app.main import create_app
from backend.app.services.evaluation_cli import DemoHashEmbedder

_AUTH_SECRET = "evaluation-api-test-signing-secret-long-enough"
_QUESTION = "What does this evaluation document explain?"
_DOCUMENT_TEXT = "This evaluation document explains testable retrieval results."


def _settings(tmp_path: Path) -> Settings:
    dataset_dir = tmp_path / "datasets"
    dataset_dir.mkdir(exist_ok=True)
    (dataset_dir / "private-sample.json").write_text(
        json.dumps(
            {
                "dataset_id": "private-sample",
                "version": "1",
                "name": "Private sample",
                "synthetic": True,
                "documents": [
                    {
                        "document_id": "sample-doc",
                        "filename": "sample.txt",
                        "text": _DOCUMENT_TEXT,
                    }
                ],
                "cases": [
                    {
                        "case_id": "sample-case",
                        "question": _QUESTION,
                        "relevant_document_ids": ["sample-doc"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    return Settings(
        _env_file=None,
        APP_ENV="testing",
        AUTHENTICATION_REQUIRED=True,
        AUTH_SECRET_KEY=_AUTH_SECRET,
        DATABASE_URL=f"sqlite:///{tmp_path / 'auth.sqlite3'}",
        EVALUATION_DATABASE_URL=f"sqlite:///{tmp_path / 'evaluation.sqlite3'}",
        EVALUATION_DATASET_DIR=dataset_dir,
        CORPUS_DIR=str(tmp_path / "documents"),
        qdrant_path=tmp_path / "qdrant",
        chunk_size_tokens=64,
        chunk_overlap_tokens=4,
        min_retrieval_score=0.0,
    )


def _register(client: TestClient, email: str) -> dict[str, str]:
    response = client.post(
        "/auth/register",
        json={
            "email": email,
            "display_name": "Evaluation Admin",
            "tenant_name": "Evaluation workspace",
            "password": "a-very-long-password-for-tests",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _csrf(client: TestClient) -> dict[str, str]:
    token = next(cookie.value for cookie in client.cookies.jar if cookie.name == "csrf_token")
    return {"X-CSRF-Token": token}


def test_evaluation_api_is_admin_only_tenant_scoped_and_omits_raw_dataset_text(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    service = SimpleNamespace(embedder=DemoHashEmbedder())
    app = create_app(settings=settings, service=service)

    with TestClient(app) as admin_client:
        assert admin_client.get("/api/v1/evaluation/datasets").status_code == 401
        admin = _register(admin_client, "admin-a@example.com")

        assert app.state.evaluation_semaphore.acquire(blocking=False)
        try:
            busy_response = admin_client.post(
                "/api/v1/evaluation/run",
                json={"dataset_id": "private-sample", "k_values": [1, 3]},
                headers=_csrf(admin_client),
            )
        finally:
            app.state.evaluation_semaphore.release()
        assert busy_response.status_code == 409

        run_response = admin_client.post(
            "/api/v1/evaluation/run",
            json={"dataset_id": "private-sample", "k_values": [1, 3]},
            headers=_csrf(admin_client),
        )
        assert run_response.status_code == 200, run_response.text
        run = run_response.json()
        run_id = run["run_id"]
        details = admin_client.get(f"/api/v1/evaluation/results/{run_id}")
        assert details.status_code == 200
        assert _QUESTION not in details.text
        assert _DOCUMENT_TEXT not in details.text
        assert "tenant_id" not in details.json()

        created_viewer = admin_client.post(
            "/auth/users",
            json={
                "email": "viewer-a@example.com",
                "display_name": "Evaluation Viewer",
                "password": "a-very-long-password-for-tests",
                "role": "VIEWER",
            },
            headers=_csrf(admin_client),
        )
        assert created_viewer.status_code == 201, created_viewer.text
        admin_client.post("/auth/logout", headers=_csrf(admin_client))
        viewer_login = admin_client.post(
            "/auth/login",
            data={
                "username": "viewer-a@example.com",
                "password": "a-very-long-password-for-tests",
            },
        )
        assert viewer_login.status_code == 200
        assert admin_client.get("/api/v1/evaluation/health").status_code == 403

    other_app = create_app(settings=settings, service=service)
    with TestClient(other_app) as other_tenant_client:
        _register(other_tenant_client, "admin-b@example.com")
        assert other_tenant_client.get("/api/v1/evaluation/results").json()["runs"] == []
        assert other_tenant_client.get(f"/api/v1/evaluation/results/{run_id}").status_code == 404
        assert (
            other_tenant_client.get(
                "/api/v1/evaluation/compare",
                params={"left_run_id": run_id, "right_run_id": run_id},
            ).status_code
            == 404
        )

    assert run["dataset_id"] == "private-sample"
    assert admin["role"] == "ADMIN"
