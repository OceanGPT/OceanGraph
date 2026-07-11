from oceangraph.config import DEFAULT_API_BASE_URL, DEFAULT_LLM_BASE_URL, DEFAULT_LLM_MODEL, load_config, mask_token


def test_config_defaults(monkeypatch):
    monkeypatch.delenv("OCEANGRAPH_API_BASE_URL", raising=False)
    monkeypatch.delenv("OCEANGRAPH_API_KEY", raising=False)
    monkeypatch.delenv("OCEANGRAPH_RUNS_DIR", raising=False)
    monkeypatch.delenv("OCEANGRAPH_TIMEOUT", raising=False)
    monkeypatch.delenv("OCEANGRAPH_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("OCEANGRAPH_LLM_API_KEY", raising=False)
    monkeypatch.delenv("OCEANGRAPH_LLM_MODEL", raising=False)
    monkeypatch.delenv("OCEANGRAPH_LLM_TIMEOUT", raising=False)

    config = load_config()

    assert config.api_base_url == DEFAULT_API_BASE_URL
    assert config.api_key == ""
    assert str(config.runs_dir) == "runs"
    assert config.timeout == 300
    assert config.llm_base_url == DEFAULT_LLM_BASE_URL
    assert config.llm_api_key == ""
    assert config.llm_model == DEFAULT_LLM_MODEL
    assert config.llm_timeout == 120


def test_config_reads_env(monkeypatch):
    monkeypatch.setenv("OCEANGRAPH_API_BASE_URL", "http://example.test/")
    monkeypatch.setenv("OCEANGRAPH_API_KEY", "og_live_test_token_1234")
    monkeypatch.setenv("OCEANGRAPH_RUNS_DIR", "custom-runs")
    monkeypatch.setenv("OCEANGRAPH_TIMEOUT", "600")
    monkeypatch.setenv("OCEANGRAPH_LLM_BASE_URL", "https://llm.example.test/v1/")
    monkeypatch.setenv("OCEANGRAPH_LLM_API_KEY", "test-llm-key-1234567890")
    monkeypatch.setenv("OCEANGRAPH_LLM_MODEL", "test-model")
    monkeypatch.setenv("OCEANGRAPH_LLM_TIMEOUT", "90")

    config = load_config()

    assert config.api_base_url == "http://example.test"
    assert config.api_key == "og_live_test_token_1234"
    assert str(config.runs_dir) == "custom-runs"
    assert config.timeout == 600
    assert config.llm_base_url == "https://llm.example.test/v1"
    assert config.llm_api_key == "test-llm-key-1234567890"
    assert config.llm_model == "test-model"
    assert config.llm_timeout == 90


def test_mask_token_does_not_leak_full_token():
    token = "og_live_abcdefghijklmnopqrstuvwxyz1234"

    masked = mask_token(token)

    assert masked == "og_live_...1234"
    assert token not in masked


def test_mask_token_handles_llm_style_key_without_leaking():
    token = "test-llm-key-1234567890"

    masked = mask_token(token)

    assert masked == "test-l...7890"
    assert token not in masked
