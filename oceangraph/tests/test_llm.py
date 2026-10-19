import pytest

from oceangraph.config import load_config
from oceangraph.llm import OpenAICompatibleLLMClient, OceanGraphLLMError, build_literature_chat_request


class FakeResponse:
    status_code = 200
    text = "ok"

    def json(self):
        return {"choices": [{"message": {"content": "{}"}}]}


def test_llm_client_requires_api_key():
    config = load_config(env={"OCEANGRAPH_LLM_API_KEY": ""})
    client = OpenAICompatibleLLMClient(config)

    with pytest.raises(OceanGraphLLMError):
        client.chat_completion([{"role": "user", "content": "hello"}])


def test_llm_client_posts_openai_compatible_request(monkeypatch):
    calls = []
    llm_key = "test-llm-key-1234567890"
    config = load_config(
        env={
            "OCEANGRAPH_LLM_BASE_URL": "https://llm.example.test/v1/",
            "OCEANGRAPH_LLM_API_KEY": llm_key,
            "OCEANGRAPH_LLM_MODEL": "test-model",
            "OCEANGRAPH_LLM_TIMEOUT": "45",
        }
    )

    def fake_post(url, json, headers, timeout):
        calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        return FakeResponse()

    monkeypatch.setattr("oceangraph.llm.requests.post", fake_post)

    client = OpenAICompatibleLLMClient(config)
    response = client.chat_completion(
        [{"role": "user", "content": "Return JSON."}],
        response_format={"type": "json_object"},
        max_tokens=1200,
    )

    assert response.status_code == 200
    assert calls[0]["url"] == "https://llm.example.test/v1/chat/completions"
    assert calls[0]["json"]["model"] == "test-model"
    assert calls[0]["json"]["response_format"] == {"type": "json_object"}
    assert calls[0]["json"]["max_tokens"] == 1200
    assert calls[0]["headers"]["Authorization"] == f"Bearer {llm_key}"
    assert calls[0]["timeout"] == 45
    assert llm_key not in str(calls[0]["json"])


def test_build_literature_chat_request_uses_json_response_format():
    request = build_literature_chat_request(
        model="test-model",
        messages=[{"role": "user", "content": "hello"}],
    )

    assert request["model"] == "test-model"
    assert request["response_format"] == {"type": "json_object"}
    assert request["temperature"] == 0.2
