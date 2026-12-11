import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from agent.graph import AgentState, AegisPipelineRunner, route_after_verification  # noqa: E402
from config import Settings  # noqa: E402
from main import create_app  # noqa: E402
from models import IncidentRecord  # noqa: E402
from store import StateStore  # noqa: E402
from watcher import CrashDetector, DockerWatcher  # noqa: E402
from ws_manager import WebSocketManager  # noqa: E402


def test_crash_detector_captures_multiline_traceback() -> None:
    detector = CrashDetector(buffer_size=100)
    lines = [
        "INFO:     Uvicorn running on http://0.0.0.0:8001",
        "Traceback (most recent call last):",
        '  File "/app/app.py", line 55, in calculate_metric',
        "    result = payload.numerator / payload.denominator",
        "ZeroDivisionError: float division by zero",
    ]
    detected = None
    for line in lines:
        res = detector.feed_line(line)
        if res is not None:
            detected = res

    assert detected is not None
    reason, trace = detected
    assert "ZeroDivisionError" in reason
    assert "Traceback (most recent call last):" in trace
    assert "line 55" in trace


def test_crash_detector_buffer_caps_at_100_lines() -> None:
    detector = CrashDetector(buffer_size=100)
    for idx in range(130):
        detector.feed_line(f"INFO: heartbeat line {idx}")
    recent = detector.get_recent_logs()
    assert len(recent) == 100
    assert recent[0] == "INFO: heartbeat line 30"
    assert recent[-1] == "INFO: heartbeat line 129"


def test_route_after_verification_branches() -> None:
    assert route_after_verification({"tests_passed": True, "retry_count": 0}) == "create_github_pr"
    assert route_after_verification({"tests_passed": False, "retry_count": 1}) == "generate_patch"
    assert route_after_verification({"tests_passed": False, "retry_count": 2}) == "generate_patch"
    assert route_after_verification({"tests_passed": False, "retry_count": 3}) == "escalate_failure"


@pytest.mark.asyncio
async def test_watcher_cooldown_prevents_duplicate_incidents(tmp_path: Path) -> None:
    settings = Settings(
        dry_run=True,
        llm_provider="heuristic",
        sandbox_base_dir=str(tmp_path / "sandboxes"),
        watcher_cooldown_seconds=60,
    )
    store = StateStore()
    ws = WebSocketManager()
    runner = AegisPipelineRunner(settings=settings, store=store, broadcast=ws.broadcast)
    watcher = DockerWatcher(settings=settings, store=store, ws_manager=ws, pipeline_runner=runner)

    async def noop_run(state: AgentState) -> AgentState:
        return state

    with patch.object(runner, "run_incident", side_effect=noop_run):
        first = await watcher.handle_detected_crash(
            container_id="cid-1234567890",
            trigger_reason="ZeroDivisionError",
            error_logs="Traceback...",
        )
        second = await watcher.handle_detected_crash(
            container_id="cid-1234567890",
            trigger_reason="ZeroDivisionError",
            error_logs="Traceback...",
        )

    assert first is not None
    assert second is None


@pytest.mark.asyncio
async def test_langgraph_pipeline_dry_run_end_to_end_with_mocked_sandbox(tmp_path: Path) -> None:
    demo_repo = BACKEND_DIR.parent / "demo-service"
    settings = Settings(
        dry_run=True,
        llm_provider="heuristic",
        sandbox_base_dir=str(tmp_path / "sandboxes"),
    )
    store = StateStore()
    events_log: List[Tuple[str, Dict[str, Any]]] = []

    async def capture_broadcast(event_type: str, payload: Dict[str, Any]) -> None:
        events_log.append((event_type, payload))

    runner = AegisPipelineRunner(settings=settings, store=store, broadcast=capture_broadcast)

    incident_id = "INC-TEST0001"
    await store.create_incident(
        IncidentRecord(
            incident_id=incident_id,
            container_id="container-demo-123",
            container_name="aegis-demo-service",
            repo_url=str(demo_repo),
            trigger_reason="ZeroDivisionError",
            error_logs=(
                "Traceback (most recent call last):\n"
                '  File "/app/app.py", line 55, in calculate_metric\n'
                "    result = payload.numerator / payload.denominator\n"
                "ZeroDivisionError: float division by zero"
            ),
            dry_run=True,
        )
    )

    initial_state: AgentState = {
        "incident_id": incident_id,
        "container_id": "container-demo-123",
        "container_name": "aegis-demo-service",
        "container_workdir": "/app",
        "repo_url": str(demo_repo),
        "error_logs": (
            "Traceback (most recent call last):\n"
            '  File "/app/app.py", line 55, in calculate_metric\n'
            "    result = payload.numerator / payload.denominator\n"
            "ZeroDivisionError: float division by zero"
        ),
        "container_metadata": {"env": {"OPENAI_API_KEY": "sk-secret-value", "APP_ENV": "dev"}},
        "relevant_files": {},
        "test_files": {},
        "root_cause_analysis": {},
        "proposed_patch": "",
        "patched_files": {},
        "test_output": "",
        "tests_passed": False,
        "retry_count": 0,
        "pr_url": "",
        "branch_name": "",
        "dry_run": True,
        "status_events": [],
    }

    with patch(
        "agent.graph._run_docker_sandbox_verification",
        return_value=(True, "4 passed in 0.42s\nSmoke test passed: {'status': 'healthy'}"),
    ):
        final_state = await runner.run_incident(initial_state)

    assert final_state["tests_passed"] is True
    assert "if payload.denominator == 0:" in final_state["proposed_patch"]
    assert final_state["branch_name"] == "aegis/fix-INC-TEST0001"
    assert final_state["pr_url"] == "local://branch/aegis/fix-INC-TEST0001"
    assert len(events_log) >= 6

    stored = await store.get_incident(incident_id)
    assert stored is not None
    assert stored.status == "resolved"
    assert stored.root_cause_analysis is not None
    assert "ZeroDivisionError" in stored.root_cause_analysis.root_cause


@pytest.mark.asyncio
async def test_langgraph_pipeline_escalates_after_three_failed_retries(tmp_path: Path) -> None:
    demo_repo = BACKEND_DIR.parent / "demo-service"
    settings = Settings(
        dry_run=True,
        llm_provider="heuristic",
        sandbox_base_dir=str(tmp_path / "sandboxes"),
    )
    store = StateStore()

    async def noop_broadcast(_event_type: str, _payload: Dict[str, Any]) -> None:
        return None

    runner = AegisPipelineRunner(settings=settings, store=store, broadcast=noop_broadcast)
    incident_id = "INC-FAIL0003"
    await store.create_incident(
        IncidentRecord(
            incident_id=incident_id,
            container_id="container-demo-999",
            container_name="aegis-demo-service",
            repo_url=str(demo_repo),
            trigger_reason="ZeroDivisionError",
            error_logs='Traceback (most recent call last):\n  File "/app/app.py", line 55\nZeroDivisionError: division by zero',
            dry_run=True,
        )
    )

    initial_state: AgentState = {
        "incident_id": incident_id,
        "container_id": "container-demo-999",
        "container_name": "aegis-demo-service",
        "container_workdir": "/app",
        "repo_url": str(demo_repo),
        "error_logs": 'Traceback (most recent call last):\n  File "/app/app.py", line 55\nZeroDivisionError: division by zero',
        "container_metadata": {},
        "retry_count": 0,
        "status_events": [],
    }

    with patch(
        "agent.graph._run_docker_sandbox_verification",
        return_value=(False, "FAILED tests/test_app.py::test_calculate_divide_by_zero_returns_400"),
    ) as mock_verify:
        final_state = await runner.run_incident(initial_state)

    assert mock_verify.call_count == 3
    assert final_state["retry_count"] == 3
    stored = await store.get_incident(incident_id)
    assert stored is not None
    assert stored.status == "escalated"


def test_fastapi_endpoints_smoke() -> None:
    os.environ["DRY_RUN"] = "true"
    os.environ["LLM_PROVIDER"] = "heuristic"
    app = create_app()
    with TestClient(app) as client:
        health_res = client.get("/api/health")
        assert health_res.status_code == 200
        assert health_res.json()["status"] == "ok"

        containers_res = client.get("/api/containers")
        assert containers_res.status_code == 200
        assert isinstance(containers_res.json(), list)

        incidents_res = client.get("/api/incidents")
        assert incidents_res.status_code == 200
        assert isinstance(incidents_res.json(), list)


def test_end_to_end_simulate_websocket_and_real_pytest_verification(tmp_path: Path) -> None:
    os.environ["DRY_RUN"] = "true"
    os.environ["LLM_PROVIDER"] = "heuristic"
    os.environ["SANDBOX_BASE_DIR"] = str(tmp_path / "e2e_sandboxes")

    def run_local_sandbox_pytest(
        sandbox_dir: str,
        incident_id: str,
        retry_count: int,
        cpu_quota: int,
        mem_limit: str,
    ) -> Tuple[bool, str]:
        del incident_id, retry_count, cpu_quota, mem_limit
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-v"],
            cwd=sandbox_dir,
            capture_output=True,
            text=True,
            timeout=30,
        )
        combined = proc.stdout + "\n" + proc.stderr
        return proc.returncode == 0, combined.strip()

    app = create_app()
    with patch("agent.graph._run_docker_sandbox_verification", side_effect=run_local_sandbox_pytest):
        with TestClient(app) as client:
            with client.websocket_connect("/ws/stream") as ws:
                snapshot = ws.receive_json()
                assert snapshot["type"] == "snapshot"
                assert snapshot["payload"]["dry_run"] is True

                sim_res = client.post(
                    "/api/incidents/simulate",
                    json={"numerator": 100.0, "denominator": 0.0, "operation": "divide"},
                )
                assert sim_res.status_code == 200
                sim_body = sim_res.json()
                assert sim_body["triggered"] is True
                incident_id = sim_body["incident_id"]
                assert incident_id is not None

                seen_nodes: List[str] = []
                resolved_incident: Dict[str, Any] = {}
                deadline = time.monotonic() + 15.0
                while time.monotonic() < deadline:
                    msg = ws.receive_json()
                    if msg["type"] == "pipeline_event":
                        payload = msg["payload"]
                        event_data = payload["event"]
                        seen_nodes.append(event_data["node"])
                        inc_data = payload.get("incident")
                        if isinstance(inc_data, dict) and inc_data.get("status") == "resolved":
                            resolved_incident = inc_data
                            break

                assert resolved_incident.get("incident_id") == incident_id
                assert "retrieve_context" in seen_nodes
                assert "diagnose_root_cause" in seen_nodes
                assert "generate_patch" in seen_nodes
                assert "verify_in_sandbox" in seen_nodes
                assert "create_github_pr" in seen_nodes
                assert "4 passed" in resolved_incident.get("test_output", "")
                assert "if payload.denominator == 0:" in resolved_incident.get("proposed_patch", "")
                assert resolved_incident.get("pr_url") == f"local://branch/aegis/fix-{incident_id}"

                fetched = client.get(f"/api/incidents/{incident_id}")
                assert fetched.status_code == 200
                assert fetched.json()["status"] == "resolved"

