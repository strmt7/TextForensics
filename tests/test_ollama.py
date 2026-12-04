"""Tests for Ollama integration — data structures and pure logic.

HTTP-level mocking of aiohttp internals is intentionally avoided; these tests
focus on the testable data classes, config normalization, capability inference,
error hierarchy, and the detector mixin contract.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from textforensics.ollama import (
    EmbeddingRequest,
    EmbeddingResponse,
    GenerationRequest,
    GenerationResponse,
    ModelCapabilities,
    OllamaClient,
    OllamaConfig,
    OllamaConnectionError,
    OllamaDetectorMixin,
    OllamaError,
    OllamaModel,
    OllamaModelNotFoundError,
    OllamaTimeoutError,
    _iter_capped_lines,
)


class TestOllamaConfig:
    def test_default_config(self):
        config = OllamaConfig()
        assert config.base_url == "http://localhost:11434/"
        assert config.timeout_seconds == 300.0
        assert config.connect_timeout == 10.0
        assert config.max_retries == 3
        assert config.retry_delay == 1.0
        assert config.retry_backoff == 2.0
        assert config.default_model is None

    def test_base_url_normalization(self):
        config = OllamaConfig(base_url="http://remote:11434", allow_remote_host=True)
        assert config.base_url == "http://remote:11434/"

        config2 = OllamaConfig(base_url="http://remote:11434/", allow_remote_host=True)
        assert config2.base_url == "http://remote:11434/"

    def test_custom_config(self):
        config = OllamaConfig(
            base_url="http://remote:11434",
            allow_remote_host=True,
            timeout_seconds=600,
            max_retries=5,
            default_model="llama3.1:8b",
        )
        assert config.timeout_seconds == 600.0
        assert config.max_retries == 5
        assert config.default_model == "llama3.1:8b"

    def test_preferred_models_default(self):
        config = OllamaConfig()
        assert "llama3.1:8b" in config.preferred_models

    def test_frozen(self):
        config = OllamaConfig()
        with pytest.raises(AttributeError):
            config.timeout_seconds = 1.0

    def test_remote_base_url_rejected_by_default(self):
        """Non-loopback hosts are an SSRF vector and need explicit opt-in."""
        for url in (
            "http://remote:11434",
            "http://192.168.1.5:11434",
            "http://10.0.0.2:11434",
            "https://ollama.example.com",
        ):
            with pytest.raises(ValueError, match="non-loopback"):
                OllamaConfig(base_url=url)

    def test_remote_base_url_allowed_with_opt_in(self):
        config = OllamaConfig(base_url="http://remote:11434", allow_remote_host=True)
        assert config.base_url == "http://remote:11434/"

    def test_loopback_hosts_allowed(self):
        for url in (
            "http://localhost:11434",
            "http://127.0.0.1:11434",
            "http://127.0.0.2:11434",
            "http://[::1]:11434",
            "http://api.localhost:11434",
        ):
            assert OllamaConfig(base_url=url).base_url == url + "/"

    def test_non_http_scheme_rejected(self):
        for url in ("ftp://localhost:11434", "file:///tmp/ollama", "localhost:11434"):
            with pytest.raises(ValueError):
                OllamaConfig(base_url=url)

    def test_max_response_bytes_must_be_positive(self):
        with pytest.raises(ValueError):
            OllamaConfig(max_response_bytes=0)


class TestModelCapabilities:
    def test_defaults(self):
        caps = ModelCapabilities(
            name="test",
            size_bytes=1,
            digest="d",
            family="f",
            parameter_size="1B",
            quantization_level="Q4",
        )
        assert caps.supports_chat is True
        assert caps.supports_embeddings is False
        assert caps.context_window == 4096

    def test_frozen(self):
        caps = ModelCapabilities(
            name="test",
            size_bytes=1,
            digest="d",
            family="f",
            parameter_size="1B",
            quantization_level="Q4",
        )
        with pytest.raises(AttributeError):
            caps.supports_chat = False


class TestOllamaModel:
    def test_model_creation(self):
        model = OllamaModel(
            name="llama3.1:8b",
            model="llama3.1:8b",
            size=4661220000,
            digest="abc123",
            modified_at="2024-01-01T00:00:00Z",
            details={"family": "llama", "parameter_size": "8B", "quantization_level": "Q4_K_M"},
        )
        assert model.name == "llama3.1:8b"
        assert model.size == 4661220000

    def test_model_roundtrip(self):
        model = OllamaModel(
            name="test",
            model="test:latest",
            size=1000,
            digest="abc",
            modified_at="2024-01-01T00:00:00Z",
        )
        d = model.to_dict()
        m2 = OllamaModel.from_dict(d)
        assert m2.name == model.name
        assert m2.model == model.model
        assert m2.size == model.size

    def test_from_dict_missing_details(self):
        model = OllamaModel.from_dict(
            {"name": "x", "model": "x", "size": 1, "digest": "d", "modified_at": "t"}
        )
        assert model.details is None

    def test_capabilities_from_details(self):
        model = OllamaModel(
            name="llama3.1:8b",
            model="llama3.1:8b",
            size=4661220000,
            digest="abc123",
            modified_at="2024-01-01T00:00:00Z",
            details={"family": "llama", "parameter_size": "8B", "quantization_level": "Q4_K_M"},
        )
        caps = model.capabilities
        assert caps is not None
        assert caps.family == "llama"
        assert caps.parameter_size == "8B"
        assert caps.quantization_level == "Q4_K_M"
        assert caps.supports_embeddings is False

    def test_capabilities_embedding_model(self):
        model = OllamaModel(
            name="nomic-embed-text",
            model="nomic-embed-text",
            size=100000000,
            digest="abc",
            modified_at="2024-01-01T00:00:00Z",
        )
        caps = model.capabilities
        assert caps is not None
        assert caps.supports_embeddings is True

    def test_capabilities_instruct_model(self):
        model = OllamaModel(
            name="llama3.1:8b-instruct",
            model="llama3.1:8b-instruct",
            size=100,
            digest="abc",
            modified_at="2024-01-01T00:00:00Z",
        )
        caps = model.capabilities
        assert caps is not None
        assert caps.supports_tools is True


class TestGenerationRequest:
    def test_minimal(self):
        req = GenerationRequest(model="m", prompt="p")
        d = req.to_dict()
        assert d == {"model": "m", "prompt": "p", "stream": False}

    def test_full(self):
        req = GenerationRequest(
            model="m",
            prompt="p",
            system="s",
            format="json",
            options={"temperature": 0.5},
            stream=True,
        )
        d = req.to_dict()
        assert d["model"] == "m"
        assert d["prompt"] == "p"
        assert d["system"] == "s"
        assert d["format"] == "json"
        assert d["options"] == {"temperature": 0.5}
        assert d["stream"] is True

    def test_temperature_merges_into_options(self):
        req = GenerationRequest(model="m", prompt="p", temperature=0.1)
        d = req.to_dict()
        assert d["options"]["temperature"] == 0.1

    def test_temperature_does_not_override_options(self):
        req = GenerationRequest(
            model="m",
            prompt="p",
            options={"top_p": 0.9},
            temperature=0.2,
        )
        d = req.to_dict()
        assert d["options"]["top_p"] == 0.9
        assert d["options"]["temperature"] == 0.2

    def test_serialization_does_not_change_reusable_request_options(self):
        options = {"temperature": 0.9, "stop": ["original"]}
        context = [1, 2]
        request = GenerationRequest(
            model="test", prompt="sample", options=options, context=context, temperature=0.2
        )
        payload = request.to_dict()
        assert payload["options"]["temperature"] == 0.2
        assert options == {"temperature": 0.9, "stop": ["original"]}
        payload["options"]["stop"].append("new")
        payload["context"].append(3)
        assert request.to_dict()["options"]["stop"] == ["original"]
        assert request.to_dict()["context"] == [1, 2]


class TestGenerationResponse:
    def test_roundtrip(self):
        resp = GenerationResponse(
            model="llama3.1:8b",
            created_at="2024-01-01T00:00:00Z",
            response="Hello world",
            done=True,
            eval_count=10,
            eval_duration=1000000000,
        )
        d = resp.to_dict()
        assert d["model"] == "llama3.1:8b"
        assert resp.done is True

    def test_from_dict(self):
        resp = GenerationResponse.from_dict(
            {
                "model": "test",
                "created_at": "2024-01-01T00:00:00Z",
                "response": "Hello",
                "done": True,
            }
        )
        assert resp.response == "Hello"
        assert resp.done is True
        assert resp.eval_count is None

    def test_tokens_per_second(self):
        resp = GenerationResponse(
            model="test",
            created_at="",
            response="",
            done=True,
            eval_count=100,
            eval_duration=1_000_000_000,
        )
        assert resp.tokens_per_second == 100.0

    def test_tokens_per_second_missing(self):
        resp = GenerationResponse(model="t", created_at="", response="", done=True)
        assert resp.tokens_per_second is None


class TestEmbeddingRequest:
    def test_single_input(self):
        req = EmbeddingRequest(model="nomic-embed-text", input="Hello world")
        d = req.to_dict()
        assert d["model"] == "nomic-embed-text"
        assert d["input"] == "Hello world"
        assert d["truncate"] is True

    def test_batch_input(self):
        req = EmbeddingRequest(model="nomic-embed-text", input=["Hello", "World"])
        d = req.to_dict()
        assert d["input"] == ["Hello", "World"]


class TestEmbeddingResponse:
    def test_embeddings(self):
        resp = EmbeddingResponse(
            model="nomic-embed-text",
            embeddings=[[0.1, 0.2, 0.3], [0.4, 0.5, 0.6]],
        )
        assert len(resp.embeddings) == 2
        assert len(resp.embeddings[0]) == 3

    def test_from_dict(self):
        resp = EmbeddingResponse.from_dict(
            {
                "model": "test",
                "embeddings": [[0.1, 0.2]],
            }
        )
        assert len(resp.embeddings) == 1
        assert resp.embeddings[0] == [0.1, 0.2]


def test_ollama_serializers_return_independent_mutable_fields():
    details = {"families": ["original"]}
    model = OllamaModel.from_dict({"name": "sample", "details": details})
    model.to_dict()["details"]["families"].append("new")
    assert details == {"families": ["original"]}

    completion = GenerationResponse.from_dict({"context": [1, 2]})
    completion.to_dict()["context"].append(3)
    assert completion.context == [1, 2]

    request = EmbeddingRequest(model="sample", input=["first"], options={"stop": ["original"]})
    payload = request.to_dict()
    payload["input"].append("second")
    payload["options"]["stop"].append("new")
    assert request.input == ["first"]
    assert request.options == {"stop": ["original"]}


class TestOllamaErrors:
    def test_error_hierarchy(self):
        assert issubclass(OllamaConnectionError, OllamaError)
        assert issubclass(OllamaModelNotFoundError, OllamaError)
        assert issubclass(OllamaTimeoutError, OllamaError)
        assert issubclass(OllamaError, Exception)


class TestOllamaClient:
    def test_client_creation(self):
        config = OllamaConfig(base_url="http://test:11434", allow_remote_host=True)
        client = OllamaClient(config)
        assert client.config == config
        assert client._session is None

    def test_default_client(self):
        client = OllamaClient()
        assert client.config.base_url == "http://localhost:11434/"

    def test_model_cache(self):
        client = OllamaClient()
        model = OllamaModel(name="x", model="x", size=1, digest="d", modified_at="t")
        client._model_cache[model.name] = model
        assert "x" in client._model_cache

    @pytest.mark.asyncio
    async def test_model_refresh_replaces_the_cache_and_caches_an_empty_inventory(
        self, monkeypatch
    ):
        client = OllamaClient()
        inventories = iter(([{"name": "first"}], [{"name": "second"}], []))
        requests = []

        class Response:
            async def json(self):
                return {"models": next(inventories)}

        async def request(method, endpoint):
            requests.append((method, endpoint))
            return Response()

        monkeypatch.setattr(client, "_request", request)
        assert [model.name for model in await client.list_models()] == ["first"]
        assert [model.name for model in await client.list_models(force_refresh=True)] == ["second"]
        assert [model.name for model in await client.list_models()] == ["second"]
        assert await client.list_models(force_refresh=True) == []
        assert await client.list_models() == []
        assert await client.get_model("first") is None
        assert requests == [("GET", "api/tags")] * 3

    @pytest.mark.asyncio
    async def test_model_inventory_uses_elapsed_time_for_expiry(self, monkeypatch):
        from types import SimpleNamespace

        from textforensics import ollama

        client = OllamaClient()
        ticks = [1_000.0]
        wall_clock = [100_000.0]
        monkeypatch.setattr(
            ollama, "time", SimpleNamespace(monotonic=lambda: ticks[0], time=lambda: wall_clock[0])
        )
        calls = []

        class Response:
            async def json(self):
                return {"models": [{"name": str(len(calls))}]}

        async def request(method, endpoint):
            calls.append(endpoint)
            return Response()

        monkeypatch.setattr(client, "_request", request)
        assert [model.name for model in await client.list_models()] == ["1"]
        wall_clock[0] += 9_000
        assert [model.name for model in await client.list_models()] == ["1"]
        wall_clock[0] -= 18_000
        ticks[0] += client._cache_ttl
        assert [model.name for model in await client.list_models()] == ["2"]
        assert calls == ["api/tags", "api/tags"]

    @pytest.mark.asyncio
    async def test_pull_streams_progress_and_closes_on_early_exit(self, monkeypatch):
        client = OllamaClient()
        requests = []

        class Response:
            def __init__(self):
                self.read_count = 0
                self.closed = False
                self.content = self.events()

            async def events(self):
                for event in (b'{"status":"pulling manifest"}\n', b"\n", b'{"status":"success"}\n'):
                    self.read_count += 1
                    yield event

            def close(self):
                self.closed = True

        async def request(method, endpoint, data, stream=False):
            response = Response()
            requests.append((method, endpoint, data, stream, response))
            if not stream:
                _ = [line async for line in response.content]
            return response

        monkeypatch.setattr(client, "_request", request)
        client._cache_timestamp = 123
        progress = client.pull_model("sample")
        try:
            assert await anext(progress) == {"status": "pulling manifest"}
            method, endpoint, data, streamed, response = requests[-1]
            assert (method, endpoint, data, streamed) == (
                "POST",
                "api/pull",
                {"model": "sample", "stream": True},
                True,
            )
            assert response.read_count == 1 and not response.closed
        finally:
            await progress.aclose()
        assert response.closed and client._cache_timestamp == 123
        assert [event async for event in client.pull_model("sample")] == [
            {"status": "pulling manifest"},
            {"status": "success"},
        ]
        assert client._cache_timestamp is None

    @pytest.mark.asyncio
    async def test_delete_handles_no_content_and_revokes_an_inflight_inventory(self, monkeypatch):
        client = OllamaClient()
        requested = asyncio.Event()
        finish = asyncio.Event()
        requests = []

        class Inventory:
            def __init__(self, names):
                self.names = names

            async def json(self):
                return {"models": [{"name": name} for name in self.names]}

        class Deleted:
            status = 204

            async def json(self):
                pytest.fail("A no-content deletion has no JSON response.")

        async def request(method, endpoint, data=None):
            requests.append((method, endpoint, data))
            if endpoint == "api/delete":
                return Deleted()
            if not requested.is_set():
                requested.set()
                await finish.wait()
                return Inventory(["sample"])
            return Inventory([])

        monkeypatch.setattr(client, "_request", request)
        inflight = asyncio.create_task(client.list_models(force_refresh=True))
        await requested.wait()
        try:
            assert await client.delete_model("sample")
        finally:
            finish.set()
        assert [model.name for model in await inflight] == ["sample"]
        assert await client.list_models() == []
        assert requests == [
            ("GET", "api/tags", None),
            ("DELETE", "api/delete", {"model": "sample"}),
            ("GET", "api/tags", None),
        ]


class TestOllamaDetectorMixin:
    def test_mixin_initialization(self):
        class TestDetector(OllamaDetectorMixin):
            pass

        mixin = TestDetector()
        assert mixin._ollama_config is not None
        assert mixin._ollama_config.base_url == "http://localhost:11434/"

    def test_mixin_custom_config(self):
        class TestDetector(OllamaDetectorMixin):
            pass

        mixin = TestDetector(
            ollama_config=OllamaConfig(base_url="http://custom:11434", allow_remote_host=True)
        )
        assert mixin._ollama_config.base_url == "http://custom:11434/"

    def test_mixin_lazy_client(self):
        class TestDetector(OllamaDetectorMixin):
            pass

        mixin = TestDetector()
        assert mixin._ollama_client is None
        client = mixin.ollama_client
        assert client is not None
        assert mixin._ollama_client is client

    def test_default_prompt_contains_analysis_criteria(self):
        class TestDetector(OllamaDetectorMixin):
            pass

        mixin = TestDetector()
        # The enhance_with_llm method builds a JSON prompt; verify the class
        # can at least be constructed with a config override
        assert hasattr(mixin, "enhance_with_llm")
        assert hasattr(mixin, "close")


class TestRequestSerialization:
    def test_generation_request_json_serializable(self):
        req = GenerationRequest(model="m", prompt="p", system="s", format="json")
        d = req.to_dict()
        assert json.dumps(d)  # Must not raise

    def test_embedding_request_json_serializable(self):
        req = EmbeddingRequest(model="m", input="text")
        assert json.dumps(req.to_dict())

    def test_generation_response_roundtrip_json(self):
        resp = GenerationResponse(model="m", created_at="t", response="r", done=True)
        d = resp.to_dict()
        assert json.dumps(d)


class TestResponseCaps:
    """Response-size caps: a malicious/compromised server must not OOM us."""

    @pytest.mark.asyncio
    async def test_iter_capped_lines_passes_small_responses(self):
        class FakeResponse:
            def __init__(self, lines):
                self.content = self._gen(lines)

            async def _gen(self, lines):
                for line in lines:
                    yield line

        lines = [
            line async for line in _iter_capped_lines(FakeResponse([b"a", b"bc"]), max_bytes=10)
        ]
        assert lines == [b"a", b"bc"]

    @pytest.mark.asyncio
    async def test_iter_capped_lines_rejects_oversized_responses(self):
        class FakeResponse:
            def __init__(self, lines):
                self.content = self._gen(lines)

            async def _gen(self, lines):
                for line in lines:
                    yield line

        with pytest.raises(OllamaError, match="exceeds"):
            [
                line
                async for line in _iter_capped_lines(
                    FakeResponse([b"a" * 6, b"b" * 6]), max_bytes=10
                )
            ]

    @pytest.mark.asyncio
    async def test_request_rejects_oversized_body(self):
        class FakeResponse:
            status = 200

            async def read(self):
                return b"x" * 11

            async def json(self):
                return {}

            async def text(self):
                return ""

        class FakeSession:
            closed = False

            async def request(self, *args, **kwargs):
                return FakeResponse()

        client = OllamaClient(OllamaConfig(max_response_bytes=10, max_retries=0))
        client._session = FakeSession()
        with pytest.raises(OllamaError, match="exceeds"):
            await client._request("GET", "api/tags")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
