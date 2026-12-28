import pytest

from scenelock import (
    FalQueueVideoProvider,
    GenerationRequest,
    ProviderAPIError,
    KlingVideoProvider,
    SeedanceVideoProvider,
    WanVideoProvider,
)


class FakeFal(FalQueueVideoProvider):
    def __init__(self, model_id="fal-ai/test/video"):
        super().__init__("test-key", model_id=model_id)
        self.calls = []
        self.responses = [
            {"request_id":"job-fal","status_url":"https://queue.fal.run/status/job-fal",
             "response_url":"https://queue.fal.run/result/job-fal"},
            {"status":"COMPLETED"},
            {"video":{"url":"https://cdn.example/video.mp4","content_type":"video/mp4"}},
        ]

    async def _request_json(self, method, url, headers, payload=None):
        self.calls.append((method,url,headers,payload))
        return self.responses.pop(0)


@pytest.mark.asyncio
async def test_fal_queue_submission_and_polling_normalize_output():
    adapter = FakeFal()
    job = await adapter.generate(GenerationRequest("A cinematic market scene"))
    assert job.job_id == "job-fal" and job.status == "queued"
    assert adapter.calls[0][0] == "POST"
    assert adapter.calls[0][3]["prompt"] == "A cinematic market scene"
    completed = await adapter.poll(job)
    assert completed.status == "succeeded"
    assert completed.output_assets[0]["uri"] == "https://cdn.example/video.mp4"
    assert adapter.calls[0][2]["Authorization"] == "Key test-key"


def test_seedance_and_wan_have_distinct_model_adapters():
    seedance = SeedanceVideoProvider("key")
    wan = WanVideoProvider("key", workspace_id="workspace123")
    assert seedance.provider_id == "seedance"
    assert seedance.model_id == "dreamina-seedance-2-6-261215"
    assert wan.provider_id == "wan"
    assert wan.model_id == "wan3.0-video"


@pytest.mark.asyncio
async def test_fal_adapter_rejects_wrong_model_and_local_reference_uri():
    adapter = FakeFal()
    with pytest.raises(ValueError, match="configured for"):
        await adapter.generate(GenerationRequest("prompt", model="other/model"))
    with pytest.raises(ValueError, match="publicly accessible HTTPS"):
        await adapter.generate(GenerationRequest(
            "prompt", reference_assets=({"uri":"scenelock://assets/a.png"},)
        ))


class FakeKling(KlingVideoProvider):
    def __init__(self):
        super().__init__("kling-test-key")
        self.calls = []
        self.responses = [
            {"code":0,"data":{"id":"kling-job","status":"submitted"}},
            {"code":0,"data":[{"id":"kling-job","status":"succeeded",
                               "task_result":{"videos":[{"url":"https://cdn.example/kling.mp4"}]}}]},
        ]

    async def _request_json(self, method, url, headers, payload=None):
        self.calls.append((method,url,headers,payload))
        return self.responses.pop(0)


@pytest.mark.asyncio
async def test_kling_native_submission_and_task_query():
    adapter = FakeKling()
    request = GenerationRequest("A market conversation", options={
        "settings":{"duration":5,"resolution":"1080p"},
        "watermark_info":{"enabled":False},
    })
    job = await adapter.generate(request)
    assert job.job_id == "kling-job"
    assert adapter.calls[0][1].endswith("/text-to-video/kling-3.0")
    assert adapter.calls[0][3]["settings"]["duration"] == 5
    assert adapter.calls[0][2]["Authorization"] == "Bearer kling-test-key"
    result = await adapter.poll(job)
    assert result.status == "succeeded"
    assert result.output_assets[0]["uri"] == "https://cdn.example/kling.mp4"
    assert "task_ids=kling-job" in adapter.calls[1][1]


def test_provider_adapters_require_credentials():
    with pytest.raises(ValueError, match="FAL_KEY"):
        FalQueueVideoProvider(None, model_id="fal-ai/test/video")
    with pytest.raises(ValueError, match="KLING_API_KEY"):
        KlingVideoProvider(None)


@pytest.mark.asyncio
async def test_fal_poll_rejects_cross_origin_queue_urls_before_sending_credentials():
    adapter = FakeFal()
    job = await adapter.generate(GenerationRequest("prompt"))
    job.metadata["status_url"] = "https://attacker.example/steal"
    with pytest.raises(ValueError, match="configured HTTPS queue origin"):
        await adapter.poll(job)
    assert len(adapter.calls) == 1


@pytest.mark.asyncio
async def test_fal_poll_rejects_jobs_from_another_provider():
    adapter = FakeFal()
    job = await adapter.generate(GenerationRequest("prompt"))
    job.metadata["provider"] = "another-tenant-provider"
    with pytest.raises(ValueError, match="different provider"):
        await adapter.poll(job)
    assert len(adapter.calls) == 1


def test_fal_requires_explicit_nonblank_byok_key_and_secure_base_url():
    with pytest.raises(ValueError, match="FAL_KEY"):
        FalQueueVideoProvider("", model_id="fal-ai/test/video")
    with pytest.raises(ValueError, match="HTTPS origin"):
        FalQueueVideoProvider("key", model_id="fal-ai/test/video", base_url="http://queue.fal.run")

    with pytest.raises(ValueError, match="HTTPS origin"):
        FalQueueVideoProvider("key", model_id="fal-ai/test/video", base_url="https://queue.fal.run/proxy")

@pytest.mark.asyncio
async def test_kling_poll_rejects_jobs_from_another_provider():
    adapter = FakeKling()
    job = await adapter.generate(GenerationRequest("prompt"))
    job.metadata["provider"] = "other-provider"
    with pytest.raises(ValueError, match="different provider"):
        await adapter.poll(job)
    assert len(adapter.calls) == 1


@pytest.mark.asyncio
async def test_kling_poll_supports_succeed_status_and_task_id_response_shape():
    adapter = FakeKling()
    job = await adapter.generate(GenerationRequest("prompt"))
    adapter.responses = [{"code": 0, "data": {"task_id": "kling-job", "task_status": "succeed",
        "task_result": {"videos": [{"url": "https://cdn.example/legacy.mp4"}]}}}]
    result = await adapter.poll(job)
    assert result.status == "succeeded"
    assert result.output_assets[0]["uri"] == "https://cdn.example/legacy.mp4"


def test_kling_rejects_blank_byok_key_and_unsafe_base_urls():
    with pytest.raises(ValueError, match="KLING_API_KEY"):
        KlingVideoProvider("")
    with pytest.raises(ValueError, match="HTTPS origin"):
        KlingVideoProvider("key", base_url="http://api-singapore.klingai.com")
    with pytest.raises(ValueError, match="HTTPS origin"):
        KlingVideoProvider("key", base_url="https://api-singapore.klingai.com/proxy")


class FakeSeedance(SeedanceVideoProvider):
    def __init__(self):
        super().__init__("ark-test-key")
        self.calls = []
        self.responses = [
            {"id": "seedance-job", "status": "queued"},
            {"id": "seedance-job", "model": "dreamina-seedance-2-6-261215",
             "status": "succeeded", "content": {"video_url": "https://cdn.example/seedance.mp4"}},
        ]

    async def _request_json(self, method, url, headers, payload=None):
        self.calls.append((method, url, headers, payload))
        return self.responses.pop(0)


@pytest.mark.asyncio
async def test_seedance_native_submission_polling_and_output_normalization():
    adapter = FakeSeedance()
    job = await adapter.generate(GenerationRequest(
        "A cinematic market scene",
        options={"duration": 5, "ratio": "16:9", "generate_audio": True},
    ))
    assert job.job_id == "seedance-job" and job.status == "queued"
    assert adapter.calls[0][0] == "POST"
    assert adapter.calls[0][1].endswith("/api/v3/contents/generations/tasks")
    assert adapter.calls[0][2]["Authorization"] == "Bearer ark-test-key"
    assert adapter.calls[0][3]["model"] == "dreamina-seedance-2-6-261215"
    assert adapter.calls[0][3]["content"] == [{"type": "text", "text": "A cinematic market scene"}]
    assert adapter.calls[0][3]["duration"] == 5
    result = await adapter.poll(job)
    assert result.status == "succeeded"
    assert result.output_assets[0]["uri"] == "https://cdn.example/seedance.mp4"
    assert adapter.calls[1][1].endswith("/seedance-job")


@pytest.mark.asyncio
async def test_seedance_maps_https_image_and_video_references():
    adapter = FakeSeedance()
    request = GenerationRequest("Use the references", reference_assets=(
        {"uri": "https://assets.example/ref.png", "kind": "image"},
        {"url": "https://assets.example/ref.mp4", "mime_type": "video/mp4"},
    ))
    await adapter.generate(request)
    assert adapter.calls[0][3]["content"] == [
        {"type": "text", "text": "Use the references"},
        {"type": "image_url", "image_url": {"url": "https://assets.example/ref.png"}},
        {"type": "video_url", "video_url": {"url": "https://assets.example/ref.mp4"}},
    ]


@pytest.mark.asyncio
async def test_seedance_poll_rejects_foreign_jobs_and_mismatched_task_ids():
    adapter = FakeSeedance()
    job = await adapter.generate(GenerationRequest("prompt"))
    job.metadata["provider"] = "other-provider"
    with pytest.raises(ValueError, match="different provider"):
        await adapter.poll(job)
    assert len(adapter.calls) == 1

    job.metadata["provider"] = "seedance"
    adapter.responses = [{"id": "another-job", "status": "running"}]
    with pytest.raises(RuntimeError, match="did not match"):
        await adapter.poll(job)


def test_seedance_requires_explicit_byok_key_and_safe_endpoint():
    with pytest.raises(ValueError, match="ARK_API_KEY"):
        SeedanceVideoProvider("")
    with pytest.raises(ValueError, match="HTTPS ModelArk"):
        SeedanceVideoProvider("key", base_url="http://ark.ap-southeast.bytepluses.com/api/v3")
    with pytest.raises(ValueError, match="HTTPS ModelArk"):
        SeedanceVideoProvider("key", base_url="https://ark.ap-southeast.bytepluses.com/proxy")


class FakeWan(WanVideoProvider):
    def __init__(self):
        super().__init__("wan-test-key", workspace_id="workspace123")
        self.calls = []
        self.responses = [
            {"output": {"task_id": "wan-job", "task_status": "PENDING"}},
            {"output": {"task_id": "wan-job", "task_status": "SUCCEEDED",
                        "video_url": "https://cdn.example/wan.mp4"},
             "usage": {"served_model": "wan3.0-video"}},
        ]

    async def _request_json(self, method, url, headers, payload=None):
        self.calls.append((method, url, headers, payload))
        return self.responses.pop(0)


@pytest.mark.asyncio
async def test_wan_native_model_studio_submission_polling_and_output():
    adapter = FakeWan()
    job = await adapter.generate(GenerationRequest(
        "A cinematic scene",
        options={"resolution": "720P", "ratio": "16:9", "duration": 5, "audio": False},
    ))
    assert job.job_id == "wan-job" and job.status == "queued"
    method, url, headers, payload = adapter.calls[0]
    assert method == "POST"
    assert url.endswith("/api/v1/services/aigc/video-generation/video-synthesis")
    assert headers["Authorization"] == "Bearer wan-test-key"
    assert headers["X-DashScope-Async"] == "enable"
    assert payload == {
        "model": "wan3.0-video",
        "input": {"prompt": "A cinematic scene"},
        "parameters": {"resolution": "720P", "ratio": "16:9", "duration": 5, "audio": False},
    }
    result = await adapter.poll(job)
    assert result.status == "succeeded"
    assert result.output_assets[0]["uri"] == "https://cdn.example/wan.mp4"
    assert adapter.calls[1][1].endswith("/api/v1/tasks/wan-job")


@pytest.mark.asyncio
async def test_wan_maps_first_last_frames_and_reference_media():
    adapter = FakeWan()
    await adapter.generate(GenerationRequest("Use the references", reference_assets=(
        {"url": "https://assets.example/first.png", "kind": "first_frame"},
        {"url": "https://assets.example/last.png", "kind": "last_frame"},
        {"url": "https://assets.example/character.png", "kind": "image"},
        {"url": "https://assets.example/clip.mp4", "kind": "video"},
        {"url": "https://assets.example/voice.mp3", "kind": "audio"},
    )))
    assert adapter.calls[0][3]["input"]["media"] == [
        {"type": "first_frame", "url": "https://assets.example/first.png"},
        {"type": "last_frame", "url": "https://assets.example/last.png"},
        {"type": "reference_image", "url": "https://assets.example/character.png"},
        {"type": "reference_video", "url": "https://assets.example/clip.mp4"},
        {"type": "reference_audio", "url": "https://assets.example/voice.mp3"},
    ]


@pytest.mark.asyncio
async def test_wan_rejects_foreign_workspace_jobs_and_mismatched_task_ids():
    adapter = FakeWan()
    job = await adapter.generate(GenerationRequest("prompt"))
    with pytest.raises(ValueError, match="different workspace"):
        await WanVideoProvider("wan-test-key", workspace_id="otherworkspace").poll(job)
    adapter.responses = [{"output": {"task_id": "other-job", "task_status": "RUNNING"}}]
    with pytest.raises(ProviderAPIError, match="did not match"):
        await adapter.poll(job)


def test_wan_requires_byok_workspace_and_region_matched_endpoint():
    with pytest.raises(ValueError, match="DASHSCOPE_API_KEY"):
        WanVideoProvider("", workspace_id="workspace123")
    with pytest.raises(ValueError, match="WAN_WORKSPACE_ID"):
        WanVideoProvider("key", workspace_id="")
    with pytest.raises(ValueError, match="workspace and region"):
        WanVideoProvider("key", workspace_id="workspace123", base_url="https://other.ap-southeast-1.maas.aliyuncs.com")
