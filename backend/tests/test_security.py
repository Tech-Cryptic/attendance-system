"""
Security regression tests that do not require a seeded database.

These guard the most important authorisation boundaries: previously the
attendance-marking, sync, embeddings and CSV-export endpoints accepted
unauthenticated requests.
"""
import pytest


def _embedding_payload():
    return {
        "session_id": "00000000-0000-0000-0000-000000000000",
        "qr_payload": "not-a-real-payload",
        "qr_signature": "not-a-real-signature",
        "embedding": [0.0] * 1024,
    }


class TestAttendanceRequiresAuth:
    def test_mark_requires_auth(self, client):
        resp = client.post("/attendance/mark", json=_embedding_payload())
        assert resp.status_code in (401, 403)

    def test_sync_requires_auth(self, client):
        resp = client.post("/attendance/sync", json={
            "records": [_embedding_payload()],
            "client_uuid": "test-uuid",
        })
        assert resp.status_code in (401, 403)


class TestEmbeddingsRequiresAuth:
    def test_embeddings_requires_auth(self, client):
        resp = client.get("/courses/CSC401/embeddings")
        assert resp.status_code in (401, 403)


class TestExportsRequireAuth:
    def test_attendance_csv_requires_auth(self, client):
        resp = client.get("/admin/export/attendance.csv")
        assert resp.status_code in (401, 403)

    def test_students_csv_requires_auth(self, client):
        resp = client.get("/admin/export/students.csv")
        assert resp.status_code in (401, 403)


class TestHealth:
    def test_health_reports_status(self, client):
        resp = client.get("/health")
        assert resp.status_code in (200, 503)
        assert "status" in resp.json()
