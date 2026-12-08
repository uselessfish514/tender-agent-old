from __future__ import annotations

from types import SimpleNamespace

from pydantic import BaseModel

from app.llm.service import ModelService


class Demo(BaseModel):
    name: str


class FakeModel:
    def __init__(self, content: str = '{"name": "ok"}', error: Exception | None = None):
        self.content = content
        self.error = error
        self.bind_options: dict = {}
        self.timeout = None

    def bind(self, **kwargs):
        self.bind_options = kwargs
        return self

    def invoke(self, messages):
        if self.error:
            raise self.error
        return SimpleNamespace(content=self.content)


class FakeFactory:
    def __init__(self, model: FakeModel, base_url: str, model_name: str = "qwen3.8-max"):
        self.model = model
        self.model_name = model_name
        self.timeout_used = None
        self.settings = SimpleNamespace(
            llm_base_url=base_url,
            llm_structured_timeout_seconds=300,
            model_for=lambda agent_type: self.model_name,
        )

    def create(self, agent_type: str, timeout: int | None = None):
        self.timeout_used = timeout
        return self.model


def test_dashscope_skips_json_object_and_thinking():
    """百炼会把嵌套数组压平，且思考模式拖慢结构化输出，两者都必须关掉。"""
    model = FakeModel()
    factory = FakeFactory(model, "https://dashscope.aliyuncs.com/compatible-mode/v1")
    service = ModelService(factory)

    result = service.structured("tender_generation", "只返回 JSON", {"a": 1}, Demo)

    assert result == Demo(name="ok")
    assert "response_format" not in model.bind_options
    assert model.bind_options["extra_body"] == {"enable_thinking": False}
    assert factory.timeout_used == 300


def test_non_dashscope_keeps_json_object():
    model = FakeModel()
    factory = FakeFactory(model, "https://api.openai.com/v1", model_name="gpt-4o-mini")
    service = ModelService(factory)

    service.structured("tender_generation", "只返回 JSON", {"a": 1}, Demo)

    assert model.bind_options["response_format"] == {"type": "json_object"}
    assert "extra_body" not in model.bind_options


def test_timeout_returns_none_instead_of_breaking_task():
    """一次网关超时不该把整份编制任务判成 failed，交给调用方降级并记复核项。"""
    model = FakeModel(error=TimeoutError("Request timed out."))
    factory = FakeFactory(model, "https://dashscope.aliyuncs.com/compatible-mode/v1")
    service = ModelService(factory)

    assert service.structured("tender_generation", "只返回 JSON", {"a": 1}, Demo) is None


def test_fenced_json_is_parsed():
    model = FakeModel(content='```json\n{"name": "围栏"}\n```')
    factory = FakeFactory(model, "https://dashscope.aliyuncs.com/compatible-mode/v1")
    service = ModelService(factory)

    assert service.structured("tender_generation", "只返回 JSON", {"a": 1}, Demo).name == "围栏"


def test_invalid_payload_returns_none():
    model = FakeModel(content='{"wrong": 1}')
    factory = FakeFactory(model, "https://dashscope.aliyuncs.com/compatible-mode/v1")
    service = ModelService(factory)

    assert service.structured("tender_generation", "只返回 JSON", {"a": 1}, Demo) is None
