import { describe, expect, it } from "vitest";
import {
  FalQueueVideoProvider, KlingVideoProvider,
  SeedanceVideoProvider, WanVideoProvider
} from "../src/index.js";

function queuedFetch(responses: unknown[]) {
  const calls: Array<{url:string;init?:RequestInit}> = [];
  const fetcher: typeof fetch = async (input, init) => {
    calls.push({url:String(input),init});
    const body = responses.shift();
    return new Response(JSON.stringify(body), {
      status: 200, headers: { "Content-Type": "application/json" }
    });
  };
  return { fetcher, calls };
}

describe("concrete generation provider adapters", () => {
  it("submits and polls fal queue jobs", async () => {
    const mock = queuedFetch([
      {request_id:"fal-job",status_url:"https://queue.fal.run/status/fal-job",response_url:"https://queue.fal.run/result/fal-job"},
      {status:"COMPLETED"},
      {video:{url:"https://cdn.example/fal.mp4",content_type:"video/mp4"}}
    ]);
    const adapter = new FalQueueVideoProvider("fal-ai/test/video","secret",{fetcher:mock.fetcher});
    const job = await adapter.generate({prompt:"cinematic scene"});
    expect(job.status).toBe("queued");
    expect(JSON.parse(String(mock.calls[0].init?.body)).prompt).toBe("cinematic scene");
    const done = await adapter.poll(job);
    expect(done.status).toBe("succeeded");
    expect(done.outputAssets?.[0].uri).toBe("https://cdn.example/fal.mp4");
    expect((mock.calls[0].init?.headers as Record<string,string>).Authorization).toBe("Key secret");
  });

  it("uses distinct Seedance and Wan model routes", () => {
    const seedance = new SeedanceVideoProvider("key");
    const wan = new WanVideoProvider("key","wan3.0-video",{workspaceId:"workspace123"});
    expect(seedance.providerId).toBe("seedance");
    expect(seedance.modelId).toBe("dreamina-seedance-2-6-261215");
    expect(seedance.displayName).toContain("ModelArk");
    expect(wan.providerId).toBe("wan");
    expect(wan.modelId).toBe("wan3.0-video");
  });

  it("submits and queries native Kling jobs", async () => {
    const mock = queuedFetch([
      {code:0,data:{id:"kling-job",status:"submitted"}},
      {code:0,data:[{id:"kling-job",status:"succeeded",task_result:{videos:[{url:"https://cdn.example/kling.mp4"}]}}]}
    ]);
    const adapter = new KlingVideoProvider("kling-secret","kling-3.0",{fetcher:mock.fetcher});
    const job = await adapter.generate({prompt:"market scene",options:{settings:{duration:5}}});
    expect(job.jobId).toBe("kling-job");
    expect(mock.calls[0].url).toContain("/text-to-video/kling-3.0");
    expect(JSON.parse(String(mock.calls[0].init?.body)).settings.duration).toBe(5);
    const done = await adapter.poll(job);
    expect(done.status).toBe("succeeded");
    expect(done.outputAssets?.[0].uri).toBe("https://cdn.example/kling.mp4");
    expect(mock.calls[1].url).toContain("task_ids=kling-job");
  });

  it("rejects missing credentials", () => {
    expect(() => new FalQueueVideoProvider("fal-ai/test/video", "")).toThrow(/FAL_KEY/);
    expect(() => new KlingVideoProvider("")).toThrow(/KLING_API_KEY/);
  });
});


  it("rejects cross-origin queue URLs before sending the BYOK key", async () => {
    const mock = queuedFetch([
      {request_id:"fal-job",status_url:"https://queue.fal.run/status/fal-job",response_url:"https://queue.fal.run/result/fal-job"}
    ]);
    const adapter = new FalQueueVideoProvider("fal-ai/test/video","secret",{fetcher:mock.fetcher});
    const job = await adapter.generate({prompt:"test"});
    job.metadata = { ...job.metadata, statusUrl: "https://attacker.example/steal" };
    await expect(adapter.poll(job)).rejects.toThrow(/configured HTTPS queue origin/);
    expect(mock.calls).toHaveLength(1);
  });

  it("rejects jobs created by a different provider adapter", async () => {
    const mock = queuedFetch([
      {request_id:"fal-job",status_url:"https://queue.fal.run/status/fal-job",response_url:"https://queue.fal.run/result/fal-job"}
    ]);
    const adapter = new FalQueueVideoProvider("fal-ai/test/video","secret",{fetcher:mock.fetcher});
    const job = await adapter.generate({prompt:"test"});
    job.metadata = { ...job.metadata, provider: "another-provider" };
    await expect(adapter.poll(job)).rejects.toThrow(/different provider/);
    expect(mock.calls).toHaveLength(1);
  });

  it("requires a nonblank BYOK key and HTTPS queue origin", () => {
    expect(() => new FalQueueVideoProvider("fal-ai/test/video","")).toThrow(/FAL_KEY/);
    expect(() => new FalQueueVideoProvider("fal-ai/test/video","key",{baseUrl:"http://queue.fal.run"})).toThrow(/HTTPS origin/);
  });

describe("Kling BYOK and task boundary validation", () => {
  it("rejects a job created by another provider before polling", async () => {
    const mock = queuedFetch([{code:0,data:{id:"kling-job",status:"submitted"}}]);
    const adapter = new KlingVideoProvider("secret","kling-3.0",{fetcher:mock.fetcher});
    const job = await adapter.generate({prompt:"test"});
    job.metadata = { ...job.metadata, provider: "another-provider" };
    await expect(adapter.poll(job)).rejects.toThrow(/different provider/);
    expect(mock.calls).toHaveLength(1);
  });
  it("supports succeed status and task_id response shape", async () => {
    const mock = queuedFetch([
      {code:0,data:{id:"kling-job",status:"submitted"}},
      {code:0,data:{task_id:"kling-job",task_status:"succeed",task_result:{videos:[{url:"https://cdn.example/kling-legacy.mp4"}]}}}
    ]);
    const adapter = new KlingVideoProvider("secret","kling-3.0",{fetcher:mock.fetcher});
    const job = await adapter.generate({prompt:"test"});
    const done = await adapter.poll(job);
    expect(done.status).toBe("succeeded");
    expect(done.outputAssets?.[0].uri).toBe("https://cdn.example/kling-legacy.mp4");
  });
  it("rejects blank BYOK credentials and unsafe base URLs", () => {
    expect(() => new KlingVideoProvider("")).toThrow(/KLING_API_KEY/);
    expect(() => new KlingVideoProvider("key","kling-3.0",{baseUrl:"http://api-singapore.klingai.com"})).toThrow(/HTTPS origin/);
    expect(() => new KlingVideoProvider("key","kling-3.0",{baseUrl:"https://api-singapore.klingai.com/proxy"})).toThrow(/HTTPS origin/);
  });
});


describe("native Seedance ModelArk adapter", () => {
  it("submits and polls native ModelArk tasks using the customer's ARK key", async () => {
    const mock = queuedFetch([
      {id:"seedance-job",status:"queued"},
      {id:"seedance-job",model:"dreamina-seedance-2-6-261215",status:"succeeded",
       content:{video_url:"https://cdn.example/seedance.mp4"}}
    ]);
    const adapter = new SeedanceVideoProvider("ark-secret","dreamina-seedance-2-6-261215",{fetcher:mock.fetcher});
    const job = await adapter.generate({prompt:"cinematic scene",options:{duration:5,ratio:"16:9"}});
    expect(job.jobId).toBe("seedance-job");
    expect(mock.calls[0].url).toContain("/api/v3/contents/generations/tasks");
    expect((mock.calls[0].init?.headers as Record<string,string>).Authorization).toBe("Bearer ark-secret");
    const payload = JSON.parse(String(mock.calls[0].init?.body));
    expect(payload.model).toBe("dreamina-seedance-2-6-261215");
    expect(payload.content).toEqual([{type:"text",text:"cinematic scene"}]);
    expect(payload.duration).toBe(5);
    const done = await adapter.poll(job);
    expect(done.status).toBe("succeeded");
    expect(done.outputAssets?.[0].uri).toBe("https://cdn.example/seedance.mp4");
    expect(mock.calls[1].url).toContain("/contents/generations/tasks/seedance-job");
  });

  it("maps public HTTPS image and video references to ModelArk content parts", async () => {
    const mock = queuedFetch([{id:"seedance-job",status:"queued"}]);
    const adapter = new SeedanceVideoProvider("key","dreamina-seedance-2-6-261215",{fetcher:mock.fetcher});
    await adapter.generate({prompt:"use references",referenceAssets:[
      {uri:"https://assets.example/ref.png",kind:"image"},
      {url:"https://assets.example/ref.mp4",mime_type:"video/mp4"}
    ]});
    expect(JSON.parse(String(mock.calls[0].init?.body)).content).toEqual([
      {type:"text",text:"use references"},
      {type:"image_url",image_url:{url:"https://assets.example/ref.png"}},
      {type:"video_url",video_url:{url:"https://assets.example/ref.mp4"}}
    ]);
  });

  it("rejects foreign tasks, mismatched task IDs, blank BYOK keys and unsafe endpoints", async () => {
    const mock = queuedFetch([{id:"seedance-job",status:"queued"},{id:"other-job",status:"running"}]);
    const adapter = new SeedanceVideoProvider("key","dreamina-seedance-2-6-261215",{fetcher:mock.fetcher});
    const job = await adapter.generate({prompt:"test"});
    await expect(adapter.poll({...job,metadata:{provider:"other"}})).rejects.toThrow(/different provider/);
    await expect(adapter.poll(job)).rejects.toThrow(/did not match/);
    expect(() => new SeedanceVideoProvider("")).toThrow(/ARK_API_KEY/);
    expect(() => new SeedanceVideoProvider("key","dreamina-seedance-2-6-261215",{baseUrl:"http://ark.ap-southeast.bytepluses.com/api/v3"})).toThrow(/HTTPS ModelArk/);
    expect(() => new SeedanceVideoProvider("key","dreamina-seedance-2-6-261215",{baseUrl:"https://ark.ap-southeast.bytepluses.com/proxy"})).toThrow(/HTTPS ModelArk/);
  });
});


describe("native Alibaba Model Studio Wan adapter", () => {
  it("submits and polls native Wan tasks with BYOK and async header", async () => {
    const mock = queuedFetch([
      {output:{task_id:"wan-job",task_status:"PENDING"}},
      {output:{task_id:"wan-job",task_status:"SUCCEEDED",video_url:"https://cdn.example/wan.mp4"},usage:{served_model:"wan3.0-video"}}
    ]);
    const adapter = new WanVideoProvider("wan-secret","wan3.0-video",{workspaceId:"workspace123",fetcher:mock.fetcher});
    const job = await adapter.generate({prompt:"cinematic scene",options:{resolution:"720P",ratio:"16:9",duration:5,audio:false}});
    expect(job.jobId).toBe("wan-job");
    expect(mock.calls[0].url).toContain("/api/v1/services/aigc/video-generation/video-synthesis");
    expect((mock.calls[0].init?.headers as Record<string,string>)["X-DashScope-Async"]).toBe("enable");
    expect((mock.calls[0].init?.headers as Record<string,string>).Authorization).toBe("Bearer wan-secret");
    const payload = JSON.parse(String(mock.calls[0].init?.body));
    expect(payload.model).toBe("wan3.0-video");
    expect(payload.parameters.duration).toBe(5);
    const done = await adapter.poll(job);
    expect(done.status).toBe("succeeded");
    expect(done.outputAssets?.[0].uri).toBe("https://cdn.example/wan.mp4");
    expect(mock.calls[1].url).toContain("/api/v1/tasks/wan-job");
  });

  it("maps first/last frames and image/video/audio reference assets", async () => {
    const mock = queuedFetch([{output:{task_id:"wan-job",task_status:"PENDING"}}]);
    const adapter = new WanVideoProvider("key","wan3.0-video",{workspaceId:"workspace123",fetcher:mock.fetcher});
    await adapter.generate({prompt:"use references",referenceAssets:[
      {url:"https://assets.example/first.png",kind:"first_frame"},
      {url:"https://assets.example/last.png",kind:"last_frame"},
      {url:"https://assets.example/character.png",kind:"image"},
      {url:"https://assets.example/clip.mp4",kind:"video"},
      {url:"https://assets.example/voice.mp3",kind:"audio"}
    ]});
    expect(JSON.parse(String(mock.calls[0].init?.body)).input.media).toEqual([
      {type:"first_frame",url:"https://assets.example/first.png"},
      {type:"last_frame",url:"https://assets.example/last.png"},
      {type:"reference_image",url:"https://assets.example/character.png"},
      {type:"reference_video",url:"https://assets.example/clip.mp4"},
      {type:"reference_audio",url:"https://assets.example/voice.mp3"}
    ]);
  });

  it("rejects foreign workspace jobs and unsafe workspace/region endpoints", async () => {
    const mock = queuedFetch([{output:{task_id:"wan-job",task_status:"PENDING"}}]);
    const adapter = new WanVideoProvider("key","wan3.0-video",{workspaceId:"workspace123",fetcher:mock.fetcher});
    const job = await adapter.generate({prompt:"test"});
    const other = new WanVideoProvider("key","wan3.0-video",{workspaceId:"otherworkspace",fetcher:mock.fetcher});
    await expect(other.poll(job)).rejects.toThrow(/different workspace/);
    expect(() => new WanVideoProvider("")).toThrow(/DASHSCOPE_API_KEY/);
    expect(() => new WanVideoProvider("key","wan3.0-video",{workspaceId:""})).toThrow(/WAN_WORKSPACE_ID/);
    expect(() => new WanVideoProvider("key","wan3.0-video",{workspaceId:"workspace123",baseUrl:"https://other.ap-southeast-1.maas.aliyuncs.com"})).toThrow(/workspace and region/);
  });
});
