import { describe, expect, it } from "vitest";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createProject, MediaLibrary, ProviderRegistry, validateGenerationRequest, type GenerationProvider } from "../src/index.js";

describe("M5 provider and media interfaces", () => {
  it("registers provider adapters", () => {
    const registry = new ProviderRegistry();
    const adapter: GenerationProvider = {
      providerId: "fake", displayName: "Fake",
      capabilities: { textToVideo: true },
      async generate() { return { jobId: "job-1", status: "queued" }; }
    };
    registry.register(adapter);
    expect(registry.get("fake")).toBe(adapter);
    expect(registry.list()).toEqual([adapter]);
    expect(() => registry.register(adapter)).toThrow(/already registered/);
    expect(() => registry.get("missing")).toThrow(/Unknown provider/);
  });

  it("validates generation prompts at runtime", () => {
    expect(() => validateGenerationRequest({ prompt: "  " })).toThrow(/must not be empty/);
    expect(() => validateGenerationRequest({ prompt: "valid", model: " model " })).toThrow(/surrounding whitespace/);
  });

  it("imports and deduplicates media by SHA-256", async () => {
    const root = await mkdtemp(join(tmpdir(), "scenelock-media-"));
    try {
      await createProject(join(root, "film"), "Film");
      const source = join(root, "ref.png");
      await writeFile(source, Buffer.from("sample"));
      const library = new MediaLibrary(join(root, "film"));
      const asset = await library.importFile(source);
      expect(await library.importFile(source)).toEqual(asset);
      expect(asset.kind).toBe("image");
      expect(asset.sha256).toHaveLength(64);
      expect(await library.listAssets()).toEqual([asset]);
      expect(await readFile(await library.resolveUri(asset.uri))).toEqual(Buffer.from("sample"));
    } finally { await rm(root, { recursive: true, force: true }); }
  });

  it("rejects imports outside a SceneLock project", async () => {
    const root = await mkdtemp(join(tmpdir(), "scenelock-media-"));
    try {
      const source = join(root, "image.png");
      await writeFile(source, "image");
      await expect(new MediaLibrary(root).importFile(source)).rejects.toThrow();
    } finally { await rm(root, { recursive: true, force: true }); }
  });

  it("rejects type mismatches and unsafe asset URIs", async () => {
    const root = await mkdtemp(join(tmpdir(), "scenelock-media-"));
    try {
      await createProject(join(root, "film"), "Film");
      const source = join(root, "clip.mp4");
      await writeFile(source, "video");
      const library = new MediaLibrary(join(root, "film"));
      await expect(library.importFile(source, "image")).rejects.toThrow(/indicates video/);
      await expect(library.resolveUri("scenelock://assets/../project.json")).rejects.toThrow(/Invalid asset URI/);
    } finally { await rm(root, { recursive: true, force: true }); }
  });
});