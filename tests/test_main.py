from engine_server.main import build_app


def test_without_model_env_maia_is_off(monkeypatch):
    monkeypatch.delenv("MAIA3_MODEL", raising=False)
    assert build_app().state.maia is None


def test_model_env_loads_maia(monkeypatch, model_path):
    monkeypatch.setenv("MAIA3_MODEL", str(model_path))
    assert build_app().state.maia.name == "maia3-5m.fp32.onnx"
