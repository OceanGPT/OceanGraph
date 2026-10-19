from oceangraph.config import (
    DEFAULT_API_BASE_URL,
    DEFAULT_EVIDENCE_SOURCE,
    DEFAULT_NETWORK_POLICY,
    DEFAULT_OFFLINE_EVIDENCE_SOURCE,
    DEFAULT_LLM_BASE_URL,
    DEFAULT_LLM_MODEL,
    load_config,
    mask_token,
)


def test_config_defaults(monkeypatch):
    monkeypatch.delenv("OCEANGRAPH_API_BASE_URL", raising=False)
    monkeypatch.delenv("OCEANGRAPH_API_KEY", raising=False)
    monkeypatch.delenv("OCEANGRAPH_SOURCE", raising=False)
    monkeypatch.delenv("OCEANGRAPH_NETWORK_POLICY", raising=False)
    monkeypatch.delenv("OCEANGRAPH_RUNS_DIR", raising=False)
    monkeypatch.delenv("OCEANGRAPH_WORKSPACES_DIR", raising=False)
    monkeypatch.delenv("OCEANGRAPH_TIMEOUT", raising=False)
    monkeypatch.delenv("OCEANGRAPH_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("OCEANGRAPH_LLM_API_KEY", raising=False)
    monkeypatch.delenv("OCEANGRAPH_LLM_MODEL", raising=False)
    monkeypatch.delenv("OCEANGRAPH_LLM_TIMEOUT", raising=False)

    config = load_config()

    assert config.api_base_url == DEFAULT_API_BASE_URL
    assert config.api_key == ""
    assert config.evidence_source == DEFAULT_EVIDENCE_SOURCE
    assert config.network_policy == DEFAULT_NETWORK_POLICY
    assert config.allows_network is True
    assert str(config.runs_dir) == "runs"
    assert str(config.workspaces_dir) == "workspaces"
    assert config.timeout == 300
    assert config.llm_base_url == DEFAULT_LLM_BASE_URL
    assert config.llm_api_key == ""
    assert config.llm_model == DEFAULT_LLM_MODEL
    assert config.llm_timeout == 120


def test_config_reads_env(monkeypatch):
    monkeypatch.setenv("OCEANGRAPH_API_BASE_URL", "http://example.test/")
    monkeypatch.setenv("OCEANGRAPH_API_KEY", "og_live_test_token_1234")
    monkeypatch.setenv("OCEANGRAPH_SOURCE", "Hosted")
    monkeypatch.setenv("OCEANGRAPH_NETWORK_POLICY", "online")
    monkeypatch.setenv("OCEANGRAPH_RUNS_DIR", "custom-runs")
    monkeypatch.setenv("OCEANGRAPH_WORKSPACES_DIR", "custom-workspaces")
    monkeypatch.setenv("OCEANGRAPH_TIMEOUT", "600")
    monkeypatch.setenv("OCEANGRAPH_LLM_BASE_URL", "https://llm.example.test/v1/")
    monkeypatch.setenv("OCEANGRAPH_LLM_API_KEY", "test-llm-key-1234567890")
    monkeypatch.setenv("OCEANGRAPH_LLM_MODEL", "test-model")
    monkeypatch.setenv("OCEANGRAPH_LLM_TIMEOUT", "90")

    config = load_config()

    assert config.api_base_url == "http://example.test"
    assert config.api_key == "og_live_test_token_1234"
    assert config.evidence_source == "hosted"
    assert config.network_policy == "online"
    assert str(config.runs_dir) == "custom-runs"
    assert str(config.workspaces_dir) == "custom-workspaces"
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


def test_explicit_offline_uses_packaged_source_even_if_env_selects_hosted():
    config = load_config(
        env={"OCEANGRAPH_SOURCE": "hosted"},
        offline=True,
    )

    assert config.network_policy == "offline"
    assert config.evidence_source == DEFAULT_OFFLINE_EVIDENCE_SOURCE
    assert config.allows_network is False
    assert config.can_call_llm is False


def test_offline_environment_defaults_to_packaged_source():
    config = load_config(env={"OCEANGRAPH_NETWORK_POLICY": "OFFLINE"})

    assert config.network_policy == "offline"
    assert config.evidence_source == DEFAULT_OFFLINE_EVIDENCE_SOURCE


def test_invalid_network_policy_is_rejected():
    import pytest

    with pytest.raises(ValueError, match="online.*offline"):
        load_config(env={"OCEANGRAPH_NETWORK_POLICY": "sometimes"})
