"""Production video-generation adapters for SceneLock.

Provider keys are supplied at construction time or via environment variables.
No credentials are written to project files, manifests, or job metadata.
"""
from __future__ import annotations

import asyncio
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from ..providers import GenerationRequest, GenerationResult, ProviderCapabilities


class ProviderAPIError(RuntimeError):
    """A provider returned an HTTP or application-level error."""


class _HTTPAdapter:
    timeout_seconds = 90

    async def _request_json(
        self, method: str, url: str, headers: dict[str, str],
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        def send() -> dict[str, Any]:
            data = None if payload is None else json.dumps(payload).encode("utf-8")
            request = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                    raw = response.read()
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")[:2000]
                raise ProviderAPIError(f"Provider HTTP {exc.code}: {detail}") from exc
            except urllib.error.URLError as exc:
                raise ProviderAPIError(f"Provider connection failed: {exc.reason}") from exc
            try:
                value = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ProviderAPIError("Provider returned invalid JSON") from exc
            if not isinstance(value, dict):
                raise ProviderAPIError("Provider response must be a JSON object")
            return value
        return await asyncio.to_thread(send)


def _output_assets(value: dict[str, Any]) -> tuple[dict[str, Any], ...]:
    candidates: list[Any] = []
    video = value.get("video")
    if isinstance(video, dict):
        candidates.append(video)
    content = value.get("content")
    if isinstance(content, dict):
        candidates.append(content)
        video_url = content.get("video_url")
        if isinstance(video_url, str):
            candidates.append({"url": video_url, "content_type": "video/mp4"})
    for key in ("videos", "output", "outputs", "assets"):
        item = value.get(key)
        if isinstance(item, list):
            candidates.extend(item)
        elif isinstance(item, dict):
            candidates.append(item)
    result = []
    for item in candidates:
        if isinstance(item, str) and item.startswith(("https://", "http://")):
            result.append({"uri": item, "kind": "video"})
        elif isinstance(item, dict):
            uri = item.get("url") or item.get("uri")
            if isinstance(uri, str) and uri.startswith(("https://", "http://")):
                result.append({
                    "uri": uri, "kind": "video",
                    "mime_type": item.get("content_type") or item.get("mime_type") or "video/mp4",
                    "metadata": {k: v for k, v in item.items() if k not in {"url", "uri"}},
                })
    return tuple(result)


def _validate_fal_queue_url(value: str, base_url: str) -> str:
    """Only send the BYOK credential to the configured fal queue origin."""
    parsed = urllib.parse.urlsplit(value)
    base = urllib.parse.urlsplit(base_url)
    if (
        parsed.scheme != "https" or not parsed.netloc
        or parsed.username or parsed.password or parsed.fragment
        or parsed.netloc.lower() != base.netloc.lower()
    ):
        raise ValueError("fal queue URLs must use the configured HTTPS queue origin")
    return value


def _normal_status(value: str) -> str:
    status = value.lower()
    if status in {"queued", "in_queue", "submitted", "pending"}:
        return "queued"
    if status in {"in_progress", "processing", "running"}:
        return "running"
    if status in {"completed", "succeeded", "succeed", "success"}:
        return "succeeded"
    if status in {"cancelled", "canceled"}:
        return "cancelled"
    if status in {"failed", "error"}:
        return "failed"
    return "running"


class FalQueueVideoProvider(_HTTPAdapter):
    """Adapter for fal's asynchronous queue API using a concrete model endpoint."""

    provider_id = "fal"
    display_name = "fal.ai"
    capabilities = ProviderCapabilities(
        text_to_video=True, image_to_video=True, video_to_video=True,
        reference_images=True, reference_video=True, audio_input=True,
        supported_models=(),
    )

    def __init__(
        self, api_key: str | None = None, *, model_id: str,
        provider_id: str = "fal", display_name: str = "fal.ai",
        base_url: str = "https://queue.fal.run",
    ) -> None:
        self.api_key = api_key if api_key is not None else os.getenv("FAL_KEY")
        if not self.api_key or not self.api_key.strip():
            raise ValueError("FAL_KEY is required")
        if (
            not model_id or model_id.startswith("/") or model_id.endswith("/")
            or any(part in {"", ".", ".."} for part in model_id.split("/"))
            or any(not (part.replace("-", "").replace("_", "").replace(".", "").isalnum())
                   for part in model_id.split("/"))
        ):
            raise ValueError("model_id must be a valid fal model path")
        self.model_id = model_id
        self.provider_id = provider_id
        self.display_name = display_name
        self.base_url = base_url.rstrip("/")
        parsed_base = urllib.parse.urlsplit(self.base_url)
        if (
            parsed_base.scheme != "https" or not parsed_base.netloc
            or parsed_base.username or parsed_base.password
            or parsed_base.path not in {"", "/"} or parsed_base.query or parsed_base.fragment
        ):
            raise ValueError("fal base_url must be an HTTPS origin")
        self.capabilities = ProviderCapabilities(
            text_to_video="text-to-video" in model_id,
            image_to_video="image-to-video" in model_id,
            video_to_video="video-to-video" in model_id,
            reference_images="image-to-video" in model_id or "reference-to-video" in model_id,
            reference_video="reference-to-video" in model_id,
            audio_input=False,
            supported_models=(model_id,),
        )

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Key {self.api_key}", "Content-Type": "application/json"}

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        model = request.model or self.model_id
        if model != self.model_id:
            raise ValueError(f"{self.provider_id} adapter is configured for {self.model_id}, not {model}")
        payload = dict(request.options)
        payload["prompt"] = request.prompt
        if request.reference_assets and not any(
            key in payload for key in ("image_url", "video_url", "image_urls", "reference_image_urls")
        ):
            urls = [item.get("url") or item.get("uri") for item in request.reference_assets]
            if len(urls) != 1 or not isinstance(urls[0], str) or not urls[0].startswith("https://"):
                raise ValueError(
                    "fal image_url accepts one publicly accessible HTTPS reference; "
                    "map multiple references explicitly in model options"
                )
            payload["image_url"] = urls[0]
        response = await self._request_json(
            "POST", f"{self.base_url}/{model}", self._headers(), payload
        )
        request_id = response.get("request_id")
        if not isinstance(request_id, str) or not request_id:
            raise ProviderAPIError("fal response did not include request_id")
        return GenerationResult(
            job_id=request_id, status="queued",
            metadata={
                "provider": self.provider_id, "model_id": model,
                "status_url": response.get("status_url"),
                "response_url": response.get("response_url"),
                "cancel_url": response.get("cancel_url"),
            },
        )

    async def poll(self, job: GenerationResult) -> GenerationResult:
        if job.metadata.get("provider") != self.provider_id:
            raise ValueError("fal job belongs to a different provider adapter")
        status_url = job.metadata.get("status_url")
        response_url = job.metadata.get("response_url")
        if not isinstance(status_url, str) or not isinstance(response_url, str):
            raise TypeError("fal job metadata is missing status_url or response_url")
        _validate_fal_queue_url(status_url, self.base_url)
        _validate_fal_queue_url(response_url, self.base_url)
        status = await self._request_json("GET", status_url, self._headers())
        normalized = _normal_status(str(status.get("status", "running")))
        if normalized != "succeeded" and normalized != "failed":
            return GenerationResult(job.job_id, normalized, metadata=job.metadata)
        if normalized == "failed":
            return GenerationResult(job.job_id, "failed", metadata={**job.metadata, "error": status.get("error")})
        result = await self._request_json("GET", response_url, self._headers())
        if result.get("error") or result.get("detail"):
            return GenerationResult(
                job.job_id, "failed", metadata={**job.metadata, "error": result.get("error") or result.get("detail")}
            )
        return GenerationResult(
            job.job_id, "succeeded", _output_assets(result),
            {**job.metadata, "result": result},
        )


class SeedanceVideoProvider(_HTTPAdapter):
    """Native BytePlus ModelArk Seedance adapter using the customer's ARK_API_KEY."""

    provider_id = "seedance"
    display_name = "BytePlus ModelArk Seedance"
    capabilities = ProviderCapabilities(
        text_to_video=True, image_to_video=True, reference_images=True,
        reference_video=True, audio_input=False,
    )

    def __init__(
        self, api_key: str | None = None, *,
        model_id: str = "dreamina-seedance-2-6-261215",
        base_url: str = "https://ark.ap-southeast.bytepluses.com/api/v3",
    ) -> None:
        self.api_key = api_key if api_key is not None else os.getenv("ARK_API_KEY")
        if not self.api_key or not self.api_key.strip():
            raise ValueError("ARK_API_KEY is required")
        if (
            not model_id or model_id.startswith("/") or model_id.endswith("/")
            or any(not (part.replace("-", "").replace("_", "").replace(".", "").isalnum())
                   for part in model_id.split("/"))
        ):
            raise ValueError("Seedance model_id must be a valid model identifier")
        parsed = urllib.parse.urlsplit(base_url.rstrip("/"))
        if (
            parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password
            or not parsed.hostname or not parsed.hostname.lower().endswith(".bytepluses.com")
            or parsed.path != "/api/v3" or parsed.query or parsed.fragment
        ):
            raise ValueError("Seedance base_url must be an HTTPS ModelArk /api/v3 endpoint")
        self.base_url = parsed.scheme + "://" + parsed.netloc + parsed.path
        self.model_id = model_id

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        model = request.model or self.model_id
        if model != self.model_id:
            raise ValueError(f"Seedance adapter is configured for {self.model_id}, not {model}")
        content: list[dict[str, Any]] = [{"type": "text", "text": request.prompt}]
        for asset in request.reference_assets:
            uri = asset.get("url") or asset.get("uri")
            if not isinstance(uri, str):
                raise TypeError("Seedance reference assets must include a public HTTPS URL")
            parsed_uri = urllib.parse.urlsplit(uri)
            if parsed_uri.scheme != "https" or not parsed_uri.netloc or parsed_uri.username or parsed_uri.password:
                raise ValueError("Seedance reference assets must use public HTTPS URLs")
            kind = str(asset.get("kind") or asset.get("type") or asset.get("mime_type") or "").lower()
            if "image" in kind or kind in {"photo", "still"}:
                content.append({"type": "image_url", "image_url": {"url": uri}})
            elif "video" in kind or kind in {"clip", "movie"}:
                content.append({"type": "video_url", "video_url": {"url": uri}})
            else:
                raise ValueError("Seedance reference assets must identify an image or video kind")
        payload = {**dict(request.options), "model": model, "content": content}
        response = await self._request_json(
            "POST", f"{self.base_url}/contents/generations/tasks", self._headers(), payload
        )
        if response.get("error"):
            raise ProviderAPIError(f"Seedance task submission failed: {response.get('error')}")
        task_id = response.get("id")
        if not isinstance(task_id, str) or not task_id:
            raise ProviderAPIError("Seedance response did not include a task ID")
        return GenerationResult(
            job_id=task_id, status=_normal_status(str(response.get("status", "queued"))),
            metadata={"provider": self.provider_id, "model_id": model},
        )

    async def poll(self, job: GenerationResult) -> GenerationResult:
        if job.metadata.get("provider") != self.provider_id:
            raise ValueError("Seedance job belongs to a different provider adapter")
        task_id = urllib.parse.quote(job.job_id, safe="")
        response = await self._request_json(
            "GET", f"{self.base_url}/contents/generations/tasks/{task_id}", self._headers()
        )
        returned_id = response.get("id")
        if returned_id is not None and returned_id != job.job_id:
            raise ProviderAPIError("Seedance task response ID did not match the requested job")
        status = _normal_status(str(response.get("status", "running")))
        if status == "failed" or str(response.get("status", "")).lower() == "expired":
            return GenerationResult(
                job.job_id, "failed",
                metadata={**job.metadata, "error": response.get("error") or response.get("message") or response.get("status")},
            )
        if status != "succeeded":
            return GenerationResult(job.job_id, status, metadata=job.metadata)
        assets = _output_assets(response)
        if not assets:
            raise ProviderAPIError("Seedance task succeeded but response did not include content.video_url")
        return GenerationResult(
            job.job_id, "succeeded", assets, {**job.metadata, "result": response}
        )


class WanVideoProvider(_HTTPAdapter):
    """Native Alibaba Cloud Model Studio Wan 3.0 asynchronous adapter.

    The customer supplies a Model Studio API key and workspace ID. Region,
    workspace, model and key must belong to the same Model Studio region.
    """

    provider_id = "wan"
    display_name = "Alibaba Cloud Model Studio Wan"
    capabilities = ProviderCapabilities(
        text_to_video=True, image_to_video=True, reference_images=True,
        reference_video=True, audio_input=True,
    )
    _REGIONS = frozenset({
        "ap-southeast-1", "cn-beijing", "us-east-1",
        "ap-northeast-1", "eu-central-1", "cn-hongkong",
    })

    def __init__(
        self, api_key: str | None = None, *,
        workspace_id: str | None = None,
        region: str = "ap-southeast-1",
        model_id: str = "wan3.0-video",
        base_url: str | None = None,
    ) -> None:
        self.api_key = api_key if api_key is not None else os.getenv("DASHSCOPE_API_KEY")
        if not self.api_key or not self.api_key.strip():
            raise ValueError("DASHSCOPE_API_KEY is required")
        self.workspace_id = workspace_id if workspace_id is not None else os.getenv("WAN_WORKSPACE_ID")
        if not self.workspace_id or not self.workspace_id.strip() or not all(
            ch.isalnum() or ch == "-" for ch in self.workspace_id
        ):
            raise ValueError("WAN_WORKSPACE_ID is required and must be a valid workspace ID")
        if region not in self._REGIONS:
            raise ValueError("Unsupported Model Studio region")
        if model_id not in {"wan3.0-video", "wan3.0-video-prime"}:
            raise ValueError("Wan model_id must be wan3.0-video or wan3.0-video-prime")
        expected_host = f"{self.workspace_id}.{region}.maas.aliyuncs.com"
        parsed = urllib.parse.urlsplit(base_url or f"https://{expected_host}")
        if (
            parsed.scheme != "https" or parsed.hostname != expected_host
            or parsed.username or parsed.password or parsed.path not in {"", "/"}
            or parsed.query or parsed.fragment
        ):
            raise ValueError("Wan base_url must match the configured workspace and region")
        self.region = region
        self.model_id = model_id
        self.base_url = f"https://{expected_host}"
        self.timeout_seconds = 90

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "X-DashScope-Async": "enable",
        }

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        model = request.model or self.model_id
        if model != self.model_id:
            raise ValueError(f"Wan adapter is configured for {self.model_id}, not {model}")
        media = []
        for asset in request.reference_assets:
            uri = asset.get("url") or asset.get("uri")
            if not isinstance(uri, str):
                raise TypeError("Wan reference assets must include a public URL")
            parsed_uri = urllib.parse.urlsplit(uri)
            if parsed_uri.scheme not in {"http", "https"} or not parsed_uri.netloc or parsed_uri.username or parsed_uri.password:
                raise ValueError("Wan reference assets must use public HTTP(S) URLs")
            kind = str(asset.get("kind") or asset.get("type") or asset.get("mime_type") or "").lower()
            if kind in {"first_frame", "last_frame", "reference_image", "reference_video", "reference_audio"}:
                media_type = kind
            elif "image" in kind or kind in {"photo", "still"}:
                media_type = "reference_image"
            elif "video" in kind or kind in {"clip", "movie"}:
                media_type = "reference_video"
            elif "audio" in kind or kind in {"sound", "music"}:
                media_type = "reference_audio"
            else:
                raise ValueError("Wan reference assets must identify an image, video, or audio type")
            media.append({"type": media_type, "url": uri})
        options = dict(request.options)
        parameters = dict(options.pop("parameters", options))
        payload = {
            "model": model,
            "input": {"prompt": request.prompt, **({"media": media} if media else {})},
            "parameters": parameters,
        }
        response = await self._request_json(
            "POST",
            f"{self.base_url}/api/v1/services/aigc/video-generation/video-synthesis",
            self._headers(),
            payload,
        )
        output = response.get("output")
        task_id = output.get("task_id") if isinstance(output, dict) else None
        if not isinstance(task_id, str) or not task_id:
            raise ProviderAPIError(str(response.get("message") or response.get("code") or "Wan response did not include output.task_id"))
        return GenerationResult(
            job_id=task_id,
            status=_normal_status(str(output.get("task_status", "pending"))),
            metadata={"provider": self.provider_id, "model_id": model, "region": self.region, "workspace_id": self.workspace_id},
        )

    async def poll(self, job: GenerationResult) -> GenerationResult:
        if job.metadata.get("provider") != self.provider_id:
            raise ValueError("Wan job belongs to a different provider adapter")
        if job.metadata.get("workspace_id") != self.workspace_id or job.metadata.get("region") != self.region:
            raise ValueError("Wan job belongs to a different workspace or region")
        task_id = urllib.parse.quote(job.job_id, safe="")
        response = await self._request_json(
            "GET", f"{self.base_url}/api/v1/tasks/{task_id}", self._headers()
        )
        output = response.get("output")
        if not isinstance(output, dict):
            raise ProviderAPIError("Wan task response did not include output")
        returned_id = output.get("task_id")
        if returned_id is not None and returned_id != job.job_id:
            raise ProviderAPIError("Wan task response ID did not match the requested job")
        status = _normal_status(str(output.get("task_status", "running")))
        if status == "failed" or str(output.get("task_status", "")).lower() in {"canceled", "unknown"}:
            return GenerationResult(
                job.job_id, "failed",
                metadata={**job.metadata, "error": response.get("message") or response.get("code") or output.get("task_status")},
            )
        if status != "succeeded":
            return GenerationResult(job.job_id, status, metadata=job.metadata)
        video_url = output.get("video_url")
        if not isinstance(video_url, str) or urllib.parse.urlsplit(video_url).scheme not in {"http", "https"}:
            raise ProviderAPIError("Wan task succeeded but did not include a valid output.video_url")
        asset = {"uri": video_url, "kind": "video", "mime_type": "video/mp4"}
        return GenerationResult(
            job.job_id, "succeeded", (asset,), {**job.metadata, "result": response},
        )


class KlingVideoProvider(_HTTPAdapter):
    """Native Kling Open Platform adapter (Bearer API key, async task lifecycle)."""

    provider_id = "kling"
    display_name = "Kling AI"
    capabilities = ProviderCapabilities(text_to_video=True)

    def __init__(
        self, api_key: str | None = None, *,
        base_url: str = "https://api-singapore.klingai.com",
        model_id: str = "kling-3.0",
    ) -> None:
        self.api_key = api_key if api_key is not None else os.getenv("KLING_API_KEY")
        if not self.api_key or not self.api_key.strip():
            raise ValueError("KLING_API_KEY is required")
        if not model_id or model_id.startswith("/") or model_id.endswith("/") or any(part in {"", ".", ".."} for part in model_id.split("/")):
            raise ValueError("Kling model_id must be a valid model path")
        parsed_base = urllib.parse.urlsplit(base_url.rstrip("/"))
        if parsed_base.scheme != "https" or not parsed_base.netloc or parsed_base.username or parsed_base.password or parsed_base.path not in {"", "/"} or parsed_base.query or parsed_base.fragment:
            raise ValueError("Kling base_url must be an HTTPS origin")
        self.base_url = parsed_base.scheme + "://" + parsed_base.netloc
        self.model_id = model_id

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        model = request.model or self.model_id
        if model != self.model_id:
            raise ValueError(f"Kling adapter is configured for {self.model_id}, not {model}")
        options = dict(request.options)
        settings = dict(options.pop("settings", {}))
        payload: dict[str, Any] = {"prompt": request.prompt, "settings": settings, "options": options}
        if request.reference_assets:
            raise ValueError("This Kling adapter endpoint is text-to-video; configure an image-to-video adapter endpoint to use reference images")
        response = await self._request_json(
            "POST", f"{self.base_url}/text-to-video/{model}", self._headers(), payload
        )
        if response.get("code", 0) not in (0, "0"):
            raise ProviderAPIError(str(response.get("message") or "Kling task submission failed"))
        data = response.get("data")
        if not isinstance(data, dict):
            raise ProviderAPIError("Kling response did not include a task object")
        task_id = data.get("id") or data.get("task_id")
        if not isinstance(task_id, str) or not task_id:
            raise ProviderAPIError("Kling response did not include a task ID")
        return GenerationResult(
            job_id=task_id, status=_normal_status(str(data.get("status", "submitted"))),
            metadata={"provider": "kling", "model_id": model},
        )

    async def poll(self, job: GenerationResult) -> GenerationResult:
        if job.metadata.get("provider") != self.provider_id:
            raise ValueError("Kling job belongs to a different provider adapter")
        url = self.base_url + "/tasks?" + urllib.parse.urlencode({"task_ids": job.job_id})
        response = await self._request_json("GET", url, self._headers())
        if response.get("code", 0) not in (0, "0"):
            raise ProviderAPIError(str(response.get("message") or "Kling task query failed"))
        data = response.get("data")
        tasks = [data] if isinstance(data, dict) else data if isinstance(data, list) else []
        task = next((x for x in tasks if isinstance(x, dict) and (x.get("id") or x.get("task_id")) == job.job_id), None)
        if not isinstance(task, dict):
            raise ProviderAPIError("Kling task was not returned by status query")
        status = _normal_status(str(task.get("status") or task.get("task_status") or "running"))
        message = task.get("message") or task.get("task_status_msg")
        if status != "succeeded":
            return GenerationResult(job.job_id, status, metadata={**job.metadata, "message": message})
        result = task.get("task_result") or task.get("result") or {}
        if not isinstance(result, dict):
            raise ProviderAPIError("Kling task result must be an object")
        return GenerationResult(job.job_id, "succeeded", _output_assets(result), {**job.metadata, "result": result})
