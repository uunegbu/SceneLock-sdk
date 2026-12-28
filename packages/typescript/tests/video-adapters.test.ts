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
    const wan = new WanVideoProvider("key");
    expect(seedance.providerId).toBe("seedance");
    expect(seedance.modelId).toContain("bytedance/seedance");
    expect(wan.providerId).toBe("wan");
    expect(wan.modelId).toContain("fal-ai/wan");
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
