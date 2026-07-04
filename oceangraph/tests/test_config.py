from oceangraph.config import DEFAULT_API_BASE_URL, load_config, mask_token


def test_config_defaults(monkeypatch):
    monkeypatch.delenv("OCEANGRAPH_API_BASE_URL", raising=False)
    monkeypatch.delenv("OCEANGRAPH_API_KEY", raising=False)
    monkeypatch.delenv("OCEANGRAPH_RUNS_DIR", raising=False)
    monkeypatch.delenv("OCEANGRAPH_TIMEOUT", raising=False)

    config = load_config()

    assert config.api_base_url == DEFAULT_API_BASE_URL
    assert config.api_key == ""
    assert str(config.runs_dir) == "runs"
    assert config.timeout == 300


def test_config_reads_env(monkeypatch):
    monkeypatch.setenv("OCEANGRAPH_API_BASE_URL", "http://example.test/")
    monkeypatch.setenv("OCEANGRAPH_API_KEY", "og_live_testtoken1234")
    monkeypatch.setenv("OCEANGRAPH_RUNS_DIR", "custom-runs")
    monkeypatch.setenv("OCEANGRAPH_TIMEOUT", "600")

    config = load_config()

    assert config.api_base_url == "http://example.test"
    assert config.api_key == "og_live_testtoken1234"
    assert str(config.runs_dir) == "custom-runs"
    assert config.timeout == 600


def test_mask_token_does_not_leak_full_token():
    token = "og_live_abcdefghijklmnopqrstuvwxyz1234"

    masked = mask_token(token)

    assert masked == "og_live_...1234"
    assert token not in masked

