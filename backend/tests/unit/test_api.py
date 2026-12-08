"""Unit & integration tests for FastAPI backend, recalculation, and project portability (SPEC 7 & 9)."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.jobs.manager import JobManager
from app.main import app


def _client_with_tmp(tmp_path: Path) -> tuple[TestClient, JobManager]:
    mgr = JobManager(base_dir=tmp_path)
    from app.api import jobs as jobs_mod
    from app.api import projects as proj_mod
    from app.jobs import manager as mgr_mod

    app.dependency_overrides[mgr_mod.get_job_manager] = lambda: mgr
    return TestClient(app), mgr


def test_health_and_positions(tmp_path: Path) -> None:
    client, _ = _client_with_tmp(tmp_path)
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    pos = client.get("/api/positions")
    assert pos.status_code == 200
    assert pos.json()["positions"]["RB"]["ko"] == "오른쪽 풀백"
    app.dependency_overrides.clear()


def test_upload_mime_validation_and_demo_lifecycle(tmp_path: Path) -> None:
    client, _ = _client_with_tmp(tmp_path)

    # Reject non-video upload
    bad = client.post(
        "/api/jobs/upload",
        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
    )
    assert bad.status_code == 400

    # Demo load (Phase 0 without video)
    demo = client.post("/api/jobs/demo?formation=4-3-3&duration_sec=20")
    assert demo.status_code == 200
    body = demo.json()
    job_id = body["job_id"]
    project_id = body["project_id"]
    assert body["stage"] == "done"
    assert body["metrics"]["teams"]["home"]["formation"]["overall"]["string"] == "4-3-3"

    # Status, result, tracks range query
    st = client.get(f"/api/jobs/{job_id}")
    assert st.status_code == 200 and st.json()["stage"] == "done"

    res = client.get(f"/api/jobs/{job_id}/result")
    assert res.status_code == 200
    assert res.json()["project_state"]["project_id"] == project_id

    tr = client.get(f"/api/jobs/{job_id}/tracks?from=0&to=5")
    assert tr.status_code == 200
    assert tr.json()["count"] > 0

    # Recalculate without re-running CV: flip home_attack_direction + override position
    rec = client.post(
        f"/api/jobs/{job_id}/recalculate",
        json={
            "roster": [
                {
                    "player_key": "home#101",
                    "track_ids": [101],
                    "team": "home",
                    "number": 99,
                    "number_source": "user",
                    "name": "Test Player",
                    "position_override": "CAM",
                }
            ]
        },
    )
    assert rec.status_code == 200
    players = rec.json()["metrics"]["teams"]["home"]["player_avg_positions"]
    target = next(p for p in players if p["player_key"] == "home#101")
    assert target["primary_position"] == "CAM"
    assert target["jersey_num"] == 99

    # Project state export & restore in a fresh folder (cross-device portability, SPEC 9 Phase 2)
    exported = client.get(f"/api/projects/state?project_id={project_id}").json()
    exported["telestration_layers"].append(
        {
            "id": "layer-test",
            "type": "pitch_text",
            "t_start": 2.0,
            "t_end": 8.0,
            "anchor": {"x": 60.0, "y": 34.0},
            "text": "압박 트리거",
            "style": {"color": "#22e1ff"},
        }
    )

    # Export synthetic MP4 with telestration (on client1 before switching override)
    exp_vid = client.post(f"/api/jobs/{job_id}/export-video", json={"layers": exported["telestration_layers"]})
    assert exp_vid.status_code == 200
    assert Path(exp_vid.json()["output_path"]).exists()

    other_dir = tmp_path / "other_device"
    client2, _ = _client_with_tmp(other_dir)
    imp = client2.post("/api/projects/state", json=exported)
    assert imp.status_code == 200
    restored = client2.get(f"/api/projects/state?project_id={project_id}").json()
    assert restored == exported

    # Relink drift check
    drift = client2.post(
        "/api/projects/relink-check",
        json={
            "expected_fingerprint": {"duration_sec": 300.0, "fps": 25.0, "width": 1920, "height": 1080, "sha256": "abc"},
            "actual_fingerprint": {"duration_sec": 300.3, "fps": 25.0, "width": 1920, "height": 1080, "sha256": "abc"},
        },
    )
    assert drift.status_code == 200
    assert drift.json()["needs_offset_correction"] is True

    app.dependency_overrides.clear()
