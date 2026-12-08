from __future__ import annotations

import json
import ipaddress
import os
import subprocess
import sys
from io import BytesIO
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from ddgs import DDGS
from pypdf import PdfReader

from app.core.config import Settings


SearchCallable = Callable[[str, int], list[dict[str, Any]]]


class WebSearchService:
    """Web-search adapter used by market-research tools."""

    def __init__(self, settings: Settings, search_callable: SearchCallable | None = None) -> None:
        self.settings = settings
        self._search_callable = search_callable

    def search(self, query: str, max_results: int | None = None) -> list[dict[str, Any]]:
        if not self.settings.web_search_enabled:
            return []
        limit = max_results or self.settings.web_search_max_results
        if self._search_callable:
            raw_results = self._search_callable(query, limit)
        elif self.settings.web_search_provider == "bailian":
            raw_results = self._search_bailian(query)
        else:
            raw_results = DDGS(timeout=self.settings.web_search_timeout_seconds).text(
                query,
                region=self.settings.web_search_region,
                safesearch="moderate",
                max_results=limit,
            )
        results: list[dict[str, Any]] = []
        seen_urls: set[str] = set()
        for item in raw_results:
            url = str(item.get("href") or item.get("url") or "").strip()
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            results.append(
                {
                    "title": str(item.get("title") or "").strip(),
                    "url": url,
                    "snippet": str(item.get("body") or item.get("snippet") or "").strip(),
                    "query": query,
                }
            )
            if len(results) >= limit:
                break
        return results

    def search_targeted(self, query: str, max_results: int | None = None) -> list[dict[str, Any]]:
        """Use a second search index for missing fields, then fall back to the configured provider.

        DDGS runs in an isolated process because inherited proxy settings on Windows
        can break its native TLS client while the Bailian connection still works.
        """
        if self._search_callable or not self.settings.web_search_enabled:
            return self.search(query, max_results=max_results)
        limit = max_results or self.settings.web_search_max_results
        script = (
            "import json,sys; from ddgs import DDGS; "
            "print(json.dumps(DDGS(timeout=12).text(sys.argv[1],region='cn-zh',"
            "max_results=int(sys.argv[2])),ensure_ascii=True))"
        )
        environment = os.environ.copy()
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            environment.pop(key, None)
        try:
            completed = subprocess.run(
                [sys.executable, "-c", script, query, str(limit)],
                env=environment, capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=30, check=True,
            )
            raw = json.loads(completed.stdout)
            results = []
            for item in raw:
                url = str(item.get("href") or item.get("url") or "").strip()
                if url and url not in {row["url"] for row in results}:
                    results.append({"title": str(item.get("title") or "").strip(), "url": url,
                                    "snippet": str(item.get("body") or "").strip(), "query": query})
                if len(results) >= limit:
                    break
            if results:
                return results
        except (subprocess.SubprocessError, ValueError, TypeError, OSError):
            pass
        return self.search(query, max_results=limit)

    def _search_bailian(self, query: str) -> list[dict[str, Any]]:
        key = self.settings.llm_api_key
        base_url = self.settings.llm_base_url
        if not key or not base_url:
            raise ValueError("百炼搜索需要配置 LLM_API_KEY 和 LLM_BASE_URL")
        parsed = urlparse(base_url)
        host = parsed.hostname or ""
        if parsed.scheme != "https" or not (
            host.endswith(".aliyuncs.com") or host == "aliyuncs.com"
        ):
            raise ValueError("百炼搜索要求 LLM_BASE_URL 使用阿里云 HTTPS 域名")
        if not parsed.path.endswith("/compatible-mode/v1"):
            raise ValueError("百炼搜索要求 LLM_BASE_URL 以 /compatible-mode/v1 结尾")
        model = self.settings.model_for("market_research")
        if not model:
            raise ValueError("百炼搜索需要配置 LLM_MODEL 或 MARKET_RESEARCH_MODEL")
        endpoints = (
            f"https://{parsed.netloc}/api/v1/services/aigc/text-generation/generation",
            f"https://{parsed.netloc}/api/v1/services/aigc/multimodal-generation/generation",
        )
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }
        base_parameters: dict[str, Any] = {
            "enable_search": True,
            "search_options": {
                "forced_search": True,
                "search_strategy": "turbo",
                "enable_source": True,
                # 不能开 prepend_search_result：开了之后百炼把检索结果只塞进提示词，
                # search_info.search_results 会返回空数组，证据链直接断掉。
                "prepend_search_result": False,
            },
        }
        last_error: Exception | None = None
        with httpx.Client(timeout=self.settings.web_search_timeout_seconds,
                          trust_env=False) as client:
            for index, endpoint in enumerate(endpoints):
                # 文本模型走 text-generation；多模态/VL 模型只认 multimodal-generation。
                # 早期实现固定用多模态端点，换到 qwen-max 一类文本模型后直接 400/404，
                # 检索结果恒为空，前端就表现为"一直搜不到产品"。
                content: Any = (
                    f"检索公开网页：{query}。只依据检索到的网页简要回答，不要编造。"
                    if index == 0 else [{"text": f"检索公开网页：{query}。简要回答。"}]
                )
                payload = {
                    "model": model,
                    "input": {"messages": [{"role": "user", "content": content}]},
                    "parameters": ({**base_parameters, "result_format": "message"}
                                   if index == 0 else
                                   {**base_parameters, "incremental_output": True}),
                }
                request_headers = dict(headers)
                if index:
                    request_headers["X-DashScope-SSE"] = "enable"
                try:
                    if index == 0:
                        response = client.post(endpoint, headers=request_headers, json=payload)
                        if response.status_code in {400, 404}:
                            last_error = httpx.HTTPStatusError(
                                f"{response.status_code}: {response.text[:200]}",
                                request=response.request, response=response)
                            continue
                        response.raise_for_status()
                        body = response.json()
                        if body.get("code"):
                            raise ValueError(f"百炼搜索失败: {body['code']}")
                        return ((body.get("output") or {}).get("search_info") or {}
                                ).get("search_results") or []
                    sources: list[dict[str, Any]] = []
                    with client.stream("POST", endpoint, headers=request_headers,
                                       json=payload) as stream:
                        stream.raise_for_status()
                        for line in stream.iter_lines():
                            if not line.startswith("data:"):
                                continue
                            chunk = line[5:].strip()
                            if not chunk or chunk == "[DONE]":
                                continue
                            event = json.loads(chunk)
                            if event.get("code"):
                                raise ValueError(f"百炼搜索失败: {event['code']}")
                            search_info = event.get("output", {}).get("search_info") or {}
                            sources.extend(search_info.get("search_results") or [])
                    return sources
                except (httpx.HTTPStatusError, ValueError) as exc:
                    last_error = exc
                    continue
        if last_error is not None:
            raise last_error
        return []

    def fetch_page(self, url: str) -> dict[str, str]:
        def validate_public_url(value: str) -> None:
            parsed = urlparse(value)
            host = (parsed.hostname or "").lower()
            if parsed.scheme not in {"http", "https"} or not host or host == "localhost" or host.endswith(".local"):
                raise ValueError("仅抓取公开 HTTP(S) 网页")
            try:
                address = ipaddress.ip_address(host)
            except ValueError:
                address = None
            if address is not None and not address.is_global:
                raise ValueError("不抓取内网地址")

        with httpx.Client(
            timeout=min(self.settings.web_search_timeout_seconds, 15),
            follow_redirects=True,
            max_redirects=3,
            headers={"User-Agent": "TenderAgentResearch/0.1"},
            trust_env=False,
            event_hooks={"request": [lambda request: validate_public_url(str(request.url))]},
        ) as client:
            response = client.get(url)
            response.raise_for_status()
        content_type = response.headers.get("content-type", "").lower()
        is_pdf = "application/pdf" in content_type or response.content.startswith(b"%PDF-")
        if not is_pdf and "text/html" not in content_type and "text/plain" not in content_type:
            raise ValueError(f"暂不解析该网页内容类型: {content_type or 'unknown'}")
        limit = 8 * 1024 * 1024 if is_pdf else 2 * 1024 * 1024
        if len(response.content) > limit:
            raise ValueError("网页内容超过大小限制")
        if is_pdf:
            reader = PdfReader(BytesIO(response.content))
            text = "\n".join((page.extract_text() or "") for page in reader.pages[:30])
            title = urlparse(url).path.rsplit("/", 1)[-1]
        elif "text/html" in content_type:
            soup = BeautifulSoup(response.text, "html.parser")
            for element in soup(["script", "style", "noscript"]):
                element.decompose()
            text = "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())
            title = soup.title.string.strip() if soup.title and soup.title.string else ""
        else:
            text = response.text
            title = ""
        if not text.strip():
            raise ValueError("网页无可读正文")
        return {"url": url, "title": title, "content": text[:20000]}
