/** Provider-neutral adapter contracts. Credentials and network calls belong to adapters. */
export interface ProviderCapabilities {
  textToVideo?: boolean; imageToVideo?: boolean; videoToVideo?: boolean;
  referenceImages?: boolean; referenceVideo?: boolean; audioInput?: boolean;
  maxDurationSeconds?: number; supportedModels?: string[];
  metadata?: Record<string, unknown>;
}
export interface GenerationRequest {
  prompt: string; model?: string; referenceAssets?: Record<string, unknown>[];
  options?: Record<string, unknown>;
}
export interface GenerationResult {
  jobId: string;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  outputAssets?: Record<string, unknown>[]; metadata?: Record<string, unknown>;
}
export interface GenerationProvider {
  readonly providerId: string; readonly displayName: string;
  readonly capabilities: ProviderCapabilities;
  generate(request: GenerationRequest): Promise<GenerationResult>;
}
export interface EditorCapabilities {
  importMedia?: boolean; createSequences?: boolean; placeClips?: boolean;
  exportTimeline?: boolean; metadata?: Record<string, unknown>;
}
export interface EditorialAdapter {
  readonly editorId: string; readonly displayName: string;
  readonly capabilities: EditorCapabilities;
  importMedia(asset: Record<string, unknown>): Promise<string>;
  createSequence(options: Record<string, unknown>): Promise<string>;
  placeClip(sequenceId: string, assetId: string, track: number, startSeconds: number, durationSeconds: number): Promise<void>;
  exportTimeline(projectPath: string, destination: string): Promise<string>;
}
export class ProviderRegistry {
  private readonly providers = new Map<string, GenerationProvider>();
  register(provider: GenerationProvider): void {
    const id = provider.providerId.trim().toLowerCase();
    if (!id || id !== provider.providerId) throw new Error("providerId must be a non-empty lowercase identifier");
    if (this.providers.has(id)) throw new Error(`Provider already registered: ${id}`);
    this.providers.set(id, provider);
  }
  get(providerId: string): GenerationProvider {
    const provider = this.providers.get(providerId);
    if (!provider) throw new Error(`Unknown provider: ${providerId}`);
    return provider;
  }
  list(): GenerationProvider[] {
    return [...this.providers.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([, value]) => value);
  }
}

/** Runtime boundary validation for data received from callers or adapters. */
export function validateGenerationRequest(request: GenerationRequest): GenerationRequest {
  if (typeof request.prompt !== "string" || request.prompt.trim().length === 0) {
    throw new Error("GenerationRequest.prompt must not be empty");
  }
  if (request.model !== undefined && request.model.trim() !== request.model) {
    throw new Error("GenerationRequest.model must not contain surrounding whitespace");
  }
  return request;
}