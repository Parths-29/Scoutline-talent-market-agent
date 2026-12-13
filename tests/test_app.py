"""API projection tests that guard raw job records from client responses."""

import time
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import scoutline.app as app_module
from scoutline.app import _public_state
from scoutline.schemas import RawJobPosting
from tests.test_graph import _build_test_graph, _posting


@pytest.fixture(autouse=True)
def auth_disabled_for_legacy_api_tests(monkeypatch) -> None:
    monkeypatch.setenv("AUTH_MODE", "off")


def test_public_state_returns_summary_counts_without_raw_postings() -> None:
    projection = _public_state({
        "values": {
            "raw_postings": [{"uid": "adzuna:private-record"}],
            "unique_postings": [{"uid": "adzuna:private-record"}],
            "fetch_errors": ["adzuna: page timed out"],
        },
        "__interrupt__": (),
    })

    assert projection["status"] == "running"
    assert projection["raw_postings_fetched"] == 1
    assert projection["unique_relevant_postings"] == 1
    assert projection["fetch_errors"] == ["adzuna: page timed out"]
    assert "raw_postings" not in projection
    assert "private-record" not in str(projection)


def test_evidence_route_returns_safe_posting(monkeypatch) -> None:
    posting = RawJobPosting(
        source="adzuna",
        source_id="123",
        title="Data Analyst",
        company="Example Co",
        location_display="Bangalore",
        country_code="IN",
        description_snippet="SQL and Python.",
        redirect_url="https://example.test/jobs/123",
        created=datetime(2026, 12, 12, tzinfo=UTC),
        salary_is_predicted=False,
    )

    class FakeGraph:
        def get_state(self, _config):
            return SimpleNamespace(
                values={
                    "unique_postings": [posting],
                    "raw_postings": [],
                }
            )

    monkeypatch.setattr(app_module, "_graph", lambda: FakeGraph())
    response = TestClient(app_module.app).get("/evidence/run-1/adzuna:123")

    assert response.status_code == 200
    body = response.json()
    assert body["uid"] == "adzuna:123"
    assert body["title"] == "Data Analyst"
    assert body["redirect_url"] == "https://example.test/jobs/123"
    assert "salary_min" not in body


def _wait_for_status(client: TestClient, thread_id: str, expected: str) -> dict:
    """Poll the checkpoint-backed API while the worker thread advances the graph."""
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        response = client.get(f"/api/runs/{thread_id}")
        if response.status_code == 200:
            state = response.json()
            if state["status"] == expected:
                return state
            if state["status"] == "error":
                raise AssertionError(state)
        time.sleep(0.02)
    raise AssertionError(f"Run {thread_id} did not reach {expected}")


def test_api_clarification_approval_and_done_payload(monkeypatch) -> None:
    monkeypatch.setenv("API_RUNS_PER_HOUR", "100")
    engineering = [
        _posting(1).model_copy(update={"title": "Software Engineer"}),
        _posting(2).model_copy(update={"title": "Software Engineer"}),
    ]
    graph, _provider = _build_test_graph(monkeypatch, engineering)
    client = TestClient(app_module.create_app(graph_factory=lambda: graph))
    started = client.post("/api/runs", json={"request": "Engineer, Texas"})
    assert started.status_code == 202
    thread_id = started.json()["thread_id"]
    paused = _wait_for_status(client, thread_id, "paused")
    assert paused["interrupt"]["type"] == "clarification"
    assert paused["interrupt"]["questions"]
    assert paused["progress"][1]["status"] == "running"

    resumed = client.post(f"/api/runs/{thread_id}/resume", json={"value": ["Software engineering"]})
    assert resumed.status_code == 200
    plan_pause = _wait_for_status(client, thread_id, "paused")
    assert plan_pause["interrupt"]["type"] == "plan_approval"
    approved = client.post(f"/api/runs/{thread_id}/resume", json={"value": "approve"})
    assert approved.status_code == 200
    done = _wait_for_status(client, thread_id, "done")
    assert done["brief"]["role"] == "Engineer"
    assert done["stats"]["demand"]["total_relevant"] == 2
    assert done["evidence"]
    assert all(len(item["snippet"]) <= 400 for item in done["evidence"].values())
    assert client.get(f"/api/runs/{thread_id}/download.json").status_code == 200
    assert client.get(f"/api/runs/{thread_id}/download.md").headers["content-type"].startswith("text/markdown")
    uid = next(iter(done["evidence"]))
    assert client.get(f"/api/evidence/{thread_id}/{uid}").status_code == 200


def test_api_rejects_resume_for_wrong_interrupt_and_unknown_thread(monkeypatch) -> None:
    graph, _provider = _build_test_graph(monkeypatch, [_posting(1), _posting(2)])
    client = TestClient(app_module.create_app(graph_factory=lambda: graph))
    started = client.post("/api/runs", json={"request": "Engineer, Texas"}).json()
    thread_id = started["thread_id"]
    _wait_for_status(client, thread_id, "paused")
    mismatch = client.post(f"/api/runs/{thread_id}/resume", json={"value": "approve"})
    assert mismatch.status_code == 409
    unknown = client.get("/api/runs/not-a-thread")
    assert unknown.status_code == 404


def test_replay_downloads_use_saved_brief_and_markdown(monkeypatch) -> None:
    monkeypatch.setenv("AUTH_MODE", "off")
    monkeypatch.setenv("DEMO_REPLAY", "true")
    client = TestClient(app_module.create_app(graph_factory=lambda: None))
    replay = client.post("/api/replay")
    assert replay.status_code == 202
    thread_id = replay.json()["thread_id"]

    first_resume = client.post(f"/api/runs/{thread_id}/resume", json={"value": ["Continue"]})
    second_resume = client.post(f"/api/runs/{thread_id}/resume", json={"value": "approve"})
    assert first_resume.json()["status"] == "paused"
    assert second_resume.json()["status"] == "done"

    json_response = client.get(f"/api/runs/{thread_id}/download.json")
    markdown_response = client.get(f"/api/runs/{thread_id}/download.md")
    assert json_response.status_code == 200
    assert json_response.json()["role"] == "Data Analyst"
    assert "attachment; filename=" in json_response.headers["content-disposition"]
    assert markdown_response.status_code == 200
    assert "attachment; filename=" in markdown_response.headers["content-disposition"]
    assert "Talent market brief" in markdown_response.text


def test_clear_request_and_per_ip_rate_limit(monkeypatch) -> None:
    monkeypatch.setenv("API_RUNS_PER_HOUR", "1")
    app_module._run_starts.clear()
    graph, _provider = _build_test_graph(monkeypatch, [_posting(1), _posting(2)])
    client = TestClient(app_module.create_app(graph_factory=lambda: graph))
    first = client.post("/api/runs", json={"request": "Data Analyst, Bangalore"})
    assert first.status_code == 202
    _wait_for_status(client, first.json()["thread_id"], "paused")  # plan approval is the only pause
    state = client.get(f"/api/runs/{first.json()['thread_id']}").json()
    assert state["interrupt"]["type"] == "plan_approval"
    limited = client.post("/api/runs", json={"request": "Data Analyst, Bangalore"})
    assert limited.status_code == 429


def test_restart_reports_checkpointed_pause_and_resume_lock(monkeypatch, tmp_path) -> None:
    db = tmp_path / "api-checkpoints.db"
    first_graph, _provider = _build_test_graph(
        monkeypatch, [_posting(1), _posting(2)], checkpoint_path=db,
    )
    thread_id = str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id}}
    first_graph.invoke({"raw_request": "Engineer, Texas", "work_mode": "unknown"}, config=config)
    first_graph.checkpointer.conn.close()

    restarted_graph, _provider = _build_test_graph(
        monkeypatch, [_posting(1), _posting(2)], checkpoint_path=db,
    )
    client = TestClient(app_module.create_app(graph_factory=lambda: restarted_graph))
    restored = client.get(f"/api/runs/{thread_id}").json()
    assert restored["status"] == "paused"
    assert restored["interrupt"]["type"] == "clarification"

    lock = app_module._resume_locks[thread_id]
    assert lock.acquire(blocking=False)
    try:
        duplicate = client.post(f"/api/runs/{thread_id}/resume", json={"value":["Software engineering"]})
        assert duplicate.status_code == 409
    finally:
        lock.release()


def test_retry_endpoint_resumes_with_none_from_saved_checkpoint(monkeypatch) -> None:
    class FailedCheckpointGraph:
        def __init__(self):
            self.values = {"run_error": "model unavailable", "raw_postings": [_posting(1)]}
            self.commands = []

        def get_state(self, _config):
            return SimpleNamespace(values=self.values, next=("write_brief",), tasks=())

        def update_state(self, _config, values):
            self.values.update(values)

        def stream(self, command, config, stream_mode):
            self.commands.append(command)
            self.values["run_error"] = ""
            return iter(())

    graph = FailedCheckpointGraph()
    client = TestClient(app_module.create_app(graph_factory=lambda: graph))
    thread_id = str(uuid.uuid4())
    app_module._replay_runs.pop(thread_id, None)
    config = app_module._config(thread_id)
    graph.values["thread_id"] = thread_id
    app_module._resume_locks.pop(thread_id, None)
    monkeypatch.setattr(app_module, "_snapshot", lambda _thread, _graph=None: graph.get_state(config))
    monkeypatch.setattr(app_module._executor, "submit", lambda fn, *args: fn(*args))
    # Fake graph lookup needs to be addressable by the requested thread ID.
    monkeypatch.setattr(app_module, "_known", lambda *_args: True, raising=False)
    response = client.post(f"/api/runs/{thread_id}/retry")
    assert response.status_code == 202
    assert graph.commands == [None]
    assert len(graph.values["raw_postings"]) == 1


def test_replay_has_two_pauses_and_explicit_label(monkeypatch) -> None:
    monkeypatch.setenv("DEMO_REPLAY", "true")
    client = TestClient(app_module.create_app())
    started = client.post("/api/replay")
    assert started.status_code == 202
    thread_id = started.json()["thread_id"]
    assert started.json()["replay"] is True
    assert started.json()["interrupt"]["type"] == "clarification"
    assert client.post(f"/api/runs/{thread_id}/resume", json={"value": ["continue"]}).json()["status"] == "paused"
    plan = client.get(f"/api/runs/{thread_id}").json()
    assert plan["replay"] is True
    assert plan["interrupt"]["type"] == "plan_approval"
    client.post(f"/api/runs/{thread_id}/resume", json={"value": "approve"})
    done = client.get(f"/api/runs/{thread_id}").json()
    assert done["status"] == "done"
    assert done["replay"] is True
    assert done["brief"]["role"] == "Data Analyst"
    assert "market_stats" not in done
    assert "demand" in done["stats"]
    assert done["brief"]["llm_unavailable"] is False
    assert all("posted" in item and "salary_text" in item for item in done["evidence"].values())


def test_legacy_contract_used_by_current_copilot_ui(monkeypatch) -> None:
    monkeypatch.setenv("API_RUNS_PER_HOUR", "100")
    graph, _provider = _build_test_graph(monkeypatch, [_posting(1), _posting(2)])
    client = TestClient(app_module.create_app(graph_factory=lambda: graph))
    started = client.post("/runs", json={"raw_request": "Data Analyst, Bangalore"})
    assert started.status_code == 202
    assert started.json()["status"] == "running"
    assert started.json()["telemetry"] == []
    thread_id = started.json()["thread_id"]
    paused = _wait_for_status(client, thread_id, "paused")
    assert paused["interrupt"]["type"] == "plan_approval"

    response = client.post(f"/runs/{thread_id}/resume", json={"value": {"approved": True}})
    assert response.status_code == 200
    assert response.json()["status"] == "running"
    final = _wait_for_status(client, thread_id, "done")
    legacy_final = client.get(f"/runs/{thread_id}").json()
    assert legacy_final["status"] == "complete"
    assert legacy_final["market_brief"]["role"] == final["brief"]["role"]
