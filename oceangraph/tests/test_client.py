from oceangraph.client import OceanGraphClient
from oceangraph.config import load_config


class DummySession:
    instances = []

    def __init__(self):
        self.trust_env = True
        self.calls = []
        self.instances.append(self)

    def get(self, url, **kwargs):
        self.calls.append(("get", url, kwargs))
        return DummyResponse()

    def post(self, url, **kwargs):
        self.calls.append(("post", url, kwargs))
        return DummyResponse()


class DummyResponse:
    status_code = 200
    text = "{}"
    headers = {"X-Request-ID": "provider-request-123"}

    def json(self):
        return {"ok": True}


def test_client_disables_environment_proxy_settings_by_default(monkeypatch):
    DummySession.instances = []
    monkeypatch.setattr("oceangraph.client.requests.Session", DummySession)
    config = load_config(env={})

    client = OceanGraphClient(config)
    response = client.health()

    assert response.status_code == 200
    assert response.request_id == "provider-request-123"
    assert DummySession.instances[0].trust_env is False
