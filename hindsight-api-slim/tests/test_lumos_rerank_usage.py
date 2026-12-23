"""测试 Cohere 兼容重排客户端（含阿里云 DashScope qwen3-rerank）向 llm_trace 上报 Token 用量。"""

from unittest.mock import MagicMock

import pytest

from hindsight_api.engine.cross_encoder import AlibabaCloudCrossEncoder
from hindsight_api.engine.llm_trace import trace_model_call


class _FakeResponse:
    def __init__(self, payload: dict):
        self.status = 200
        self._payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def json(self, content_type=None):
        return self._payload

    async def text(self):
        return ""


class _FakeSession:
    def __init__(self, payload: dict):
        self._payload = payload

    def post(self, url, headers=None, json=None):
        return _FakeResponse(self._payload)


@pytest.mark.asyncio
async def test_alibaba_rerank_reports_usage_tokens_to_span_recorder(monkeypatch):
    """DashScope 返回 usage.total_tokens 时，trace_model_call 应记录非空 input_tokens 与厂商模型信息。"""
    recorded: list[dict] = []

    class _FakeRecorder:
        def record_llm_call(self, **kwargs):
            recorded.append(kwargs)

    monkeypatch.setattr("hindsight_api.engine.llm_trace.get_span_recorder", lambda: _FakeRecorder())

    encoder = AlibabaCloudCrossEncoder(api_key="test-key", model="qwen3-rerank")
    await encoder.initialize()
    fake_loop_session = MagicMock()
    fake_loop_session.get.return_value = _FakeSession(
        {
            "results": [
                {"index": 0, "relevance_score": 0.91},
                {"index": 1, "relevance_score": 0.42},
            ],
            "usage": {"total_tokens": 1280},
        }
    )
    encoder._client._session = fake_loop_session

    scores = await trace_model_call(
        encoder,
        "rerank",
        2,
        lambda: encoder._predict([("今天去哪了", "上午去了公园"), ("今天去哪了", "昨天吃了拉面")]),
    )

    assert scores == [0.91, 0.42]
    assert len(recorded) == 1
    assert recorded[0]["provider"] == "alibaba"
    assert recorded[0]["model"] == "qwen3-rerank"
    assert recorded[0]["scope"] == "rerank"
    assert recorded[0]["input_tokens"] == 1280
    assert recorded[0]["output_tokens"] == 0
