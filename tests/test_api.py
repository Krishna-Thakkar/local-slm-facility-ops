from fastapi.testclient import TestClient

from app.llm import ModelUnavailable
from app.main import create_app
from tests.conftest import DATA, FakeModel, call, say


def client(tmp_path, *replies):
    return TestClient(create_app(FakeModel(*replies), tmp_path / "ops.db", DATA))


def test_chat_returns_answer_and_tool_calls(tmp_path):
    api = client(tmp_path, call("get_building", building="GIFT-D1"), say("Vikram Desai."))
    body = api.post("/chat", json={"session_id": "a", "message": "Who runs GIFT-D1?"}).json()
    assert body["answer"] == "Vikram Desai."
    assert body["tool_calls"][0]["name"] == "get_building"


def test_work_orders_survive_a_restart(tmp_path):
    api = client(tmp_path, call("create_work_order", building="D1", sop_id="SOP-H02"), say("Done."))
    api.post("/chat", json={"session_id": "a", "message": "Raise a work order for D1 chilled water"})
    restarted = client(tmp_path)
    assert restarted.get("/work-orders").json()[0]["team"] == "HVAC-Critical"


def test_health_reports_loaded_model(tmp_path):
    api = client(tmp_path)
    assert api.get("/health").json()["model_loaded"] is True


def test_health_is_503_until_loaded(tmp_path):
    model = FakeModel()
    model.status = lambda: {"server": True, "downloaded": True, "loaded": False}
    api = TestClient(create_app(model, tmp_path / "ops.db", DATA))
    assert api.get("/health").status_code == 503


def test_model_down_gives_503(tmp_path):
    model = FakeModel()

    def fail(messages, tools):
        raise ModelUnavailable("down")
    model.chat = fail
    api = TestClient(create_app(model, tmp_path / "ops.db", DATA))
    assert api.post("/chat", json={"session_id": "a", "message": "hi"}).status_code == 503


def test_empty_message_is_rejected(tmp_path):
    assert client(tmp_path).post("/chat", json={"session_id": "a", "message": ""}).status_code == 422
