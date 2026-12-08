import json

import httpx
import pytest

from app.core.config import Settings
from app.services import web_search
from app.services.web_search import WebSearchService


def settings_for(tmp_path, **overrides) -> Settings:
    values = {
        "database_url": f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        "web_search_provider": "bailian",
        "llm_base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "llm_api_key": "test-key",
        "llm_model": "qwen-max",
        "web_search_timeout_seconds": 30,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def patch_transport(monkeypatch, respond):
    real_client = httpx.Client
    transport = httpx.MockTransport(respond)
    monkeypatch.setattr(web_search.httpx, "Client",
                        lambda **kwargs: real_client(transport=transport, **kwargs))


def test_bailian_search_uses_text_generation_endpoint(monkeypatch, tmp_path):
    """文本模型走 text-generation：多模态端点对 qwen-max 直接 400，检索会全文为空。"""
    requests = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={
            "output": {"search_info": {"search_results": [
                {"title": "产品资料", "url": "https://example.com/product"},
                {"title": "重复", "url": "https://example.com/product"},
            ]}},
        })

    patch_transport(monkeypatch, respond)

    results = WebSearchService(settings_for(tmp_path)).search("医用冰箱", max_results=6)

    assert len(results) == 1
    assert results[0]["url"] == "https://example.com/product"
    assert results[0]["query"] == "医用冰箱"
    assert len(requests) == 1
    request = requests[0]
    assert request.url.path.endswith("/text-generation/generation")
    assert request.headers["Authorization"] == "Bearer test-key"
    body = json.loads(request.content)
    assert body["model"] == "qwen-max"
    assert body["parameters"]["enable_search"] is True
    assert body["parameters"]["search_options"]["enable_source"] is True
    assert body["parameters"]["search_options"]["forced_search"] is True
    assert body["parameters"]["result_format"] == "message"


def test_bailian_search_falls_back_to_multimodal_for_vl_models(monkeypatch, tmp_path):
    requests = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("/text-generation/generation"):
            return httpx.Response(400, json={"code": "InvalidParameter", "message": "model not support"})
        return httpx.Response(
            200,
            text=(
                'data: {"output":{"search_info":{"search_results":['
                '{"title":"产品资料","url":"https://example.com/vl"}]}}}\n\n'
                'data: [DONE]\n\n'
            ),
            headers={"content-type": "text/event-stream"},
        )

    patch_transport(monkeypatch, respond)

    results = WebSearchService(settings_for(tmp_path, llm_model="qwen-vl-max")).search("医用冰箱")

    assert [item["url"] for item in results] == ["https://example.com/vl"]
    assert [request.url.path for request in requests] == [
        "/api/v1/services/aigc/text-generation/generation",
        "/api/v1/services/aigc/multimodal-generation/generation",
    ]
    assert requests[1].headers["X-DashScope-SSE"] == "enable"


def test_bailian_search_surfaces_quota_errors(monkeypatch, tmp_path):
    """额度/权限错误必须抛出，不能悄悄变成"检索到 0 条"。"""

    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={
            "code": "AllocationQuota.FreeTierOnly", "message": "Free quota exhausted.",
        })

    patch_transport(monkeypatch, respond)

    with pytest.raises(httpx.HTTPStatusError):
        WebSearchService(settings_for(tmp_path)).search("医用冰箱")


def test_bailian_search_rejects_non_aliyun_host(tmp_path):
    with pytest.raises(ValueError, match="阿里云 HTTPS"):
        WebSearchService(settings_for(
            tmp_path, llm_base_url="https://example.com/compatible-mode/v1")).search("test")
