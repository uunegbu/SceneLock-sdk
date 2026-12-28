import type { GenerationProvider, GenerationRequest, GenerationResult, ProviderCapabilities } from "./providers.js";

export class ProviderAPIError extends Error {
  constructor(message: string) { super(message); this.name = "ProviderAPIError"; }
}
type Json = Record<string, any>;
type Fetcher = typeof fetch;

function validateFalQueueUrl(value: string, baseUrl: string): string {
  let parsed: URL, base: URL;
  try { parsed = new URL(value); base = new URL(baseUrl); }
  catch { throw new Error("fal queue URL is invalid"); }
  if (parsed.protocol !== "https:" || parsed.origin !== base.origin ||
      parsed.username || parsed.password || parsed.hash) {
    throw new Error("fal queue URLs must use the configured HTTPS queue origin");
  }
  return value;
}

function normalizeStatus(value: string): GenerationResult["status"] {
  const status = value.toLowerCase();
  if (["queued", "in_queue", "submitted", "pending"].includes(status)) return "queued";
  if (["in_progress", "processing", "running"].includes(status)) return "running";
  if (["completed", "succeeded", "succeed", "success"].includes(status)) return "succeeded";
  if (["cancelled", "canceled"].includes(status)) return "cancelled";
  if (["failed", "error"].includes(status)) return "failed";
  return "running";
}
function outputAssets(value: Json): Record<string, unknown>[] {
  const candidates: any[] = [];
  if (value.video && typeof value.video === "object") candidates.push(value.video);
  if (value.content && typeof value.content === "object") {
    candidates.push(value.content);
    if (typeof value.content.video_url === "string") candidates.push({ url: value.content.video_url, content_type: "video/mp4" });
  }
  for (const key of ["videos", "output", "outputs", "assets"]) {
    const item = value[key];
    if (Array.isArray(item)) candidates.push(...item);
    else if (item && typeof item === "object") candidates.push(item);
  }
  return candidates.flatMap(item => {
    const uri = typeof item === "string" ? item : item?.url ?? item?.uri;
    return typeof uri === "string" && /^https?:\/\//.test(uri)
      ? [{ uri, kind: "video", mime_type: item?.content_type ?? item?.mime_type ?? "video/mp4" }]
      : [];
  });
}

abstract class HttpAdapter {
  protected constructor(protected readonly fetcher: Fetcher = fetch) {}
  protected async request(method: string, url: string, headers: Record<string, string>, payload?: Json): Promise<Json> {
    const response = await this.fetcher(url, {
      method, headers,
      ...(payload ? { body: JSON.stringify(payload) } : {})
    });
    const raw = await response.text();
    let value: Json;
    try { value = JSON.parse(raw) as Json; }
    catch { throw new ProviderAPIError("Provider returned invalid JSON"); }
    if (!response.ok) throw new ProviderAPIError(`Provider HTTP ${response.status}: ${raw.slice(0, 1500)}`);
    if (!value || typeof value !== "object" || Array.isArray(value)) {
      throw new ProviderAPIError("Provider response must be a JSON object");
    }
    return value;
  }
}

export class FalQueueVideoProvider extends HttpAdapter implements GenerationProvider {
  readonly providerId: string;
  readonly displayName: string;
  readonly capabilities: ProviderCapabilities;
  constructor(
    readonly modelId: string,
    private readonly apiKey: string = process.env.FAL_KEY ?? "",
    options: { providerId?: string; displayName?: string; baseUrl?: string; fetcher?: Fetcher } = {}
  ) {
    super(options.fetcher);
    if (!apiKey || !apiKey.trim()) throw new Error("FAL_KEY is required");
    if (!modelId || modelId.startsWith("/") || modelId.endsWith("/") ||
        modelId.split("/").some(part => !part || part === "." || part === ".." || !/^[A-Za-z0-9._-]+$/.test(part))) {
      throw new Error("Invalid fal model ID");
    }
    this.providerId = options.providerId ?? "fal";
    this.displayName = options.displayName ?? "fal.ai";
    this.baseUrl = (options.baseUrl ?? "https://queue.fal.run").replace(/\/$/, "");
    let parsedBase: URL;
    try { parsedBase = new URL(this.baseUrl); }
    catch { throw new Error("fal baseUrl must be an HTTPS origin"); }
    if (parsedBase.protocol !== "https:" || parsedBase.username || parsedBase.password ||
        parsedBase.pathname !== "/" || parsedBase.search || parsedBase.hash) {
      throw new Error("fal baseUrl must be an HTTPS origin");
    }
    this.capabilities = {
      textToVideo: modelId.includes("text-to-video"),
      imageToVideo: modelId.includes("image-to-video"),
      videoToVideo: modelId.includes("video-to-video"),
      referenceImages: modelId.includes("image-to-video") || modelId.includes("reference-to-video"),
      referenceVideo: modelId.includes("reference-to-video"),
      audioInput: false,
      supportedModels: [modelId]
    };
  }
  private readonly baseUrl: string;
  private headers(): Record<string, string> {
    return { Authorization: `Key ${this.apiKey || process.env.FAL_KEY}`, "Content-Type": "application/json" };
  }
  async generate(request: GenerationRequest): Promise<GenerationResult> {
    if (request.model && request.model !== this.modelId) throw new Error(`Adapter is configured for ${this.modelId}`);
    const payload: Json = { ...(request.options ?? {}), prompt: request.prompt };
    if (request.referenceAssets?.length && !payload.image_url && !payload.video_url && !payload.image_urls) {
      const urls = request.referenceAssets.map(item => item.url ?? item.uri);
      if (urls.length !== 1 || typeof urls[0] !== "string" || !urls[0].startsWith("https://")) {
        throw new Error("fal image_url accepts one publicly accessible HTTPS reference; map multiple references explicitly in model options");
      }
      payload.image_url = urls[0];
    }
    const response = await this.request("POST", `${this.baseUrl}/${this.modelId}`, this.headers(), payload);
    if (typeof response.request_id !== "string") throw new ProviderAPIError("fal response did not include request_id");
    return {
      jobId: response.request_id, status: "queued",
      metadata: {
        provider: this.providerId, modelId: this.modelId,
        statusUrl: response.status_url, responseUrl: response.response_url,
        cancelUrl: response.cancel_url
      }
    };
  }
  async poll(job: GenerationResult): Promise<GenerationResult> {
    if (job.metadata?.provider !== this.providerId) throw new Error("fal job belongs to a different provider adapter");
    const statusUrl = job.metadata?.statusUrl, responseUrl = job.metadata?.responseUrl;
    if (typeof statusUrl !== "string" || typeof responseUrl !== "string") throw new Error("fal job metadata is missing queue URLs");
    validateFalQueueUrl(statusUrl, this.baseUrl);
    validateFalQueueUrl(responseUrl, this.baseUrl);
    const status = await this.request("GET", statusUrl, this.headers());
    const normalized = normalizeStatus(String(status.status ?? "running"));
    if (normalized === "failed") return { ...job, status: "failed", metadata: { ...job.metadata, error: status.error } };
    if (normalized !== "succeeded") return { ...job, status: normalized };
    const result = await this.request("GET", responseUrl, this.headers());
    if (result.error || result.detail) {
      return { ...job, status: "failed", metadata: { ...job.metadata, error: result.error ?? result.detail } };
    }
    return { ...job, status: "succeeded", outputAssets: outputAssets(result), metadata: { ...job.metadata, result } };
  }
}

export class SeedanceVideoProvider extends HttpAdapter implements GenerationProvider {
  readonly providerId = "seedance";
  readonly displayName = "BytePlus ModelArk Seedance";
  readonly capabilities: ProviderCapabilities;
  private readonly baseUrl: string;
  constructor(
    private readonly apiKey: string = process.env.ARK_API_KEY ?? "",
    readonly modelId = "dreamina-seedance-2-6-261215",
    options: { baseUrl?: string; fetcher?: Fetcher } | Fetcher = {}
  ) {
    const normalized = typeof options === "function" ? { fetcher: options } : options;
    super(normalized.fetcher);
    if (!apiKey || !apiKey.trim()) throw new Error("ARK_API_KEY is required");
    if (!modelId || modelId.startsWith("/") || modelId.endsWith("/") ||
        modelId.split("/").some(part => !part || part === "." || part === ".." || !/^[A-Za-z0-9._-]+$/.test(part))) {
      throw new Error("Invalid Seedance model ID");
    }
    this.baseUrl = (normalized.baseUrl ?? "https://ark.ap-southeast.bytepluses.com/api/v3").replace(/\/$/, "");
    let parsed: URL;
    try { parsed = new URL(this.baseUrl); } catch { throw new Error("Seedance baseUrl must be an HTTPS ModelArk /api/v3 endpoint"); }
    if (parsed.protocol !== "https:" || parsed.username || parsed.password ||
        !parsed.hostname.toLowerCase().endsWith(".bytepluses.com") ||
        parsed.pathname !== "/api/v3" || parsed.search || parsed.hash) {
      throw new Error("Seedance baseUrl must be an HTTPS ModelArk /api/v3 endpoint");
    }
    this.capabilities = {
      textToVideo: true, imageToVideo: true, referenceImages: true, referenceVideo: true,
      supportedModels: [modelId]
    };
  }
  private headers(): Record<string, string> {
    return { Authorization: `Bearer ${this.apiKey}`, "Content-Type": "application/json" };
  }
  async generate(request: GenerationRequest): Promise<GenerationResult> {
    if (request.model && request.model !== this.modelId) throw new Error(`Seedance adapter is configured for ${this.modelId}`);
    const content: Json[] = [{ type: "text", text: request.prompt }];
    for (const asset of request.referenceAssets ?? []) {
      const uri = asset.url ?? asset.uri;
      if (typeof uri !== "string") throw new Error("Seedance reference assets must include a public HTTPS URL");
      let parsed: URL;
      try { parsed = new URL(uri); } catch { throw new Error("Seedance reference assets must use public HTTPS URLs"); }
      if (parsed.protocol !== "https:" || parsed.username || parsed.password) throw new Error("Seedance reference assets must use public HTTPS URLs");
      const kind = String(asset.kind ?? asset.type ?? asset.mime_type ?? "").toLowerCase();
      if (kind.includes("image") || ["photo", "still"].includes(kind)) content.push({ type: "image_url", image_url: { url: uri } });
      else if (kind.includes("video") || ["clip", "movie"].includes(kind)) content.push({ type: "video_url", video_url: { url: uri } });
      else throw new Error("Seedance reference assets must identify an image or video kind");
    }
    const payload: Json = { ...(request.options ?? {}), model: this.modelId, content };
    const response = await this.request("POST", `${this.baseUrl}/contents/generations/tasks`, this.headers(), payload);
    if (response.error) throw new ProviderAPIError(`Seedance task submission failed: ${String(response.error)}`);
    if (typeof response.id !== "string" || !response.id) throw new ProviderAPIError("Seedance response did not include a task ID");
    return {
      jobId: response.id, status: normalizeStatus(String(response.status ?? "queued")),
      metadata: { provider: this.providerId, modelId: this.modelId }
    };
  }
  async poll(job: GenerationResult): Promise<GenerationResult> {
    if (job.metadata?.provider !== this.providerId) throw new Error("Seedance job belongs to a different provider adapter");
    const taskId = encodeURIComponent(job.jobId);
    const response = await this.request("GET", `${this.baseUrl}/contents/generations/tasks/${taskId}`, this.headers());
    if (response.id !== undefined && response.id !== job.jobId) throw new ProviderAPIError("Seedance task response ID did not match the requested job");
    const status = normalizeStatus(String(response.status ?? "running"));
    if (status === "failed" || String(response.status ?? "").toLowerCase() === "expired") {
      return { ...job, status: "failed", metadata: { ...job.metadata, error: response.error ?? response.message ?? response.status } };
    }
    if (status !== "succeeded") return { ...job, status };
    const assets = outputAssets(response);
    if (!assets.length) throw new ProviderAPIError("Seedance task succeeded but response did not include content.video_url");
    return { ...job, status: "succeeded", outputAssets: assets, metadata: { ...job.metadata, result: response } };
  }
}
export class WanVideoProvider extends FalQueueVideoProvider {
  constructor(apiKey?: string, modelId = "fal-ai/wan/v2.7/text-to-video", fetcher?: Fetcher) {
    super(modelId, apiKey ?? process.env.FAL_KEY ?? "", {
      providerId: "wan", displayName: "Wan via fal.ai", fetcher
    });
  }
}

export class KlingVideoProvider extends HttpAdapter implements GenerationProvider {
  readonly providerId = "kling";
  readonly displayName = "Kling AI";
  readonly capabilities: ProviderCapabilities = { textToVideo: true };
  private readonly baseUrl: string;
  constructor(
    private readonly apiKey: string = process.env.KLING_API_KEY ?? "",
    readonly modelId = "kling-3.0",
    options: { baseUrl?: string; fetcher?: Fetcher } = {}
  ) {
    super(options.fetcher);
    if (!apiKey || !apiKey.trim()) throw new Error("KLING_API_KEY is required");
    if (!modelId || modelId.startsWith("/") || modelId.endsWith("/") || modelId.split("/").some(part => !part || part === "." || part === ".." || !/^[A-Za-z0-9._-]+$/.test(part))) throw new Error("Invalid Kling model ID");
    this.baseUrl = (options.baseUrl ?? "https://api-singapore.klingai.com").replace(/\/$/, "");
    let parsedBase: URL;
    try { parsedBase = new URL(this.baseUrl); } catch { throw new Error("Kling baseUrl must be an HTTPS origin"); }
    if (parsedBase.protocol !== "https:" || parsedBase.username || parsedBase.password || parsedBase.pathname !== "/" || parsedBase.search || parsedBase.hash) throw new Error("Kling baseUrl must be an HTTPS origin");
  }
  private headers(): Record<string, string> {
    return { Authorization: `Bearer ${this.apiKey}`, "Content-Type": "application/json" };
  }
  async generate(request: GenerationRequest): Promise<GenerationResult> {
    if (request.model && request.model !== this.modelId) throw new Error(`Kling adapter is configured for ${this.modelId}`);
    const options: Json = { ...(request.options ?? {}) };
    const settings = { ...(options.settings ?? {}) };
    delete options.settings;
    const payload: Json = { prompt: request.prompt, settings, options };
    if (request.referenceAssets?.length) {
      throw new Error("This Kling adapter endpoint is text-to-video; configure an image-to-video adapter endpoint to use reference images");
    }
    const response = await this.request("POST", `${this.baseUrl}/text-to-video/${this.modelId}`, this.headers(), payload);
    if (response.code !== 0 && response.code !== "0") throw new ProviderAPIError(String(response.message ?? "Kling task submission failed"));
    const id = response.data?.id ?? response.data?.task_id;
    if (typeof id !== "string" || !id) throw new ProviderAPIError("Kling response did not include a task ID");
    return { jobId: id, status: normalizeStatus(String(response.data.status ?? "submitted")), metadata: { provider: "kling", modelId: this.modelId } };
  }
  async poll(job: GenerationResult): Promise<GenerationResult> {
    if (job.metadata?.provider !== this.providerId) throw new Error("Kling job belongs to a different provider adapter");
    const url = this.baseUrl + "/tasks?" + new URLSearchParams({ task_ids: job.jobId }).toString();
    const response = await this.request("GET", url, this.headers());
    if (response.code !== 0 && response.code !== "0") throw new ProviderAPIError(String(response.message ?? "Kling task query failed"));
    const tasks = Array.isArray(response.data) ? response.data : response.data && typeof response.data === "object" ? [response.data] : [];
    const task = tasks.find((item: Json) => (item.id ?? item.task_id) === job.jobId);
    if (!task) throw new ProviderAPIError("Kling task was not returned by status query");
    const normalized = normalizeStatus(String(task.status ?? task.task_status ?? "running"));
    const message = task.message ?? task.task_status_msg;
    if (normalized !== "succeeded") return { ...job, status: normalized, metadata: { ...job.metadata, message } };
    const result = task.task_result ?? task.result ?? {};
    if (!result || typeof result !== "object" || Array.isArray(result)) throw new ProviderAPIError("Kling task result must be an object");
    return { ...job, status: "succeeded", outputAssets: outputAssets(result), metadata: { ...job.metadata, result } };
  }
}
