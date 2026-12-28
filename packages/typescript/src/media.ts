import { createHash, randomUUID } from "node:crypto";
import { createReadStream } from "node:fs";
import { copyFile, mkdir, readFile, rename, stat, writeFile } from "node:fs/promises";
import { basename, dirname, extname, join, resolve } from "node:path";
import { realpath } from "node:fs/promises";
import { validateContract, type AssetReference } from "./index.js";

const extensions: Record<string, "image"|"video"|"audio"|"document"> = {
  ".png":"image",".jpg":"image",".jpeg":"image",".webp":"image",".gif":"image",
  ".tif":"image",".tiff":"image",".bmp":"image",".mp4":"video",".mov":"video",
  ".m4v":"video",".mkv":"video",".webm":"video",".avi":"video",".mxf":"video",
  ".wav":"audio",".mp3":"audio",".aac":"audio",".m4a":"audio",".flac":"audio",
  ".ogg":"audio",".pdf":"document",".txt":"document",".json":"document",
  ".csv":"document",".srt":"document",".vtt":"document"
};
const mimes: Record<string,string> = {
  ".png":"image/png",".jpg":"image/jpeg",".jpeg":"image/jpeg",".webp":"image/webp",".gif":"image/gif",".tif":"image/tiff",".tiff":"image/tiff",".bmp":"image/bmp",
  ".mp4":"video/mp4",".mov":"video/quicktime",".mkv":"video/x-matroska",
  ".wav":"audio/wav",".mp3":"audio/mpeg",".m4a":"audio/mp4",
  ".pdf":"application/pdf",".txt":"text/plain",".json":"application/json",
  ".csv":"text/csv",".srt":"text/plain",".vtt":"text/vtt"
};
export class MediaLibrary {
  private readonly metadataPath: string;
  private readonly assetsPath: string;
  private readonly manifestPath: string;
  constructor(projectPath: string) {
    const root = join(resolve(projectPath), ".scenelock");
    this.metadataPath = root;
    this.assetsPath = join(root, "assets");
    this.manifestPath = join(this.assetsPath, "index.json");
  }
  private async ensureProject(): Promise<void> {
    const info = await stat(this.metadataPath);
    if (!info.isDirectory()) throw new Error("Not a SceneLock project");
  }
  private async manifest(): Promise<AssetReference[]> {
    await this.ensureProject();
    try {
      const value: unknown = JSON.parse(await readFile(this.manifestPath,"utf8"));
      if (!Array.isArray(value)) throw new Error("Asset manifest must be an array");
      return value as AssetReference[];
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code === "ENOENT") return [];
      throw error;
    }
  }
  async importFile(sourcePath: string, kind?: AssetReference["kind"]): Promise<AssetReference> {
    await this.ensureProject();
    const source = resolve(sourcePath), info = await stat(source);
    if (!info.isFile()) throw new Error("Media source must be a regular file");
    const ext = extname(source).toLowerCase(), inferred = extensions[ext], assetKind = kind ?? inferred;
    if (!assetKind) throw new Error(`Unsupported media type: ${ext || "(no extension)"}`);
    if (inferred && kind && inferred !== kind) throw new Error(`File extension indicates ${inferred}, not ${kind}`);
    const digest = createHash("sha256");
    for await (const chunk of createReadStream(source)) digest.update(chunk);
    const sha = digest.digest("hex");
    const filename = sha + ext;
    await mkdir(this.assetsPath,{recursive:true});
    try { await copyFile(source,join(this.assetsPath,filename),1); }
    catch (error) { if ((error as NodeJS.ErrnoException).code !== "EEXIST") throw error; }
    const manifest = await this.manifest(), found = manifest.find(item => item.sha256 === sha);
    if (found) return found;
    const asset: AssetReference ={
      id: randomUUID(), kind: assetKind, uri: `scenelock://assets/${filename}`,
      mime_type: mimes[ext] ?? "application/octet-stream", sha256: sha,
      metadata: { filename: basename(source), size_bytes: info.size, imported_at: new Date().toISOString() }
    };
    validateContract("AssetReference",asset);
    manifest.push(asset);
    const temp = this.manifestPath + "." + randomUUID() + ".tmp";
    await writeFile(temp,JSON.stringify(manifest,null,2)+"\n",{encoding:"utf8",flag:"wx"});
    await rename(temp,this.manifestPath);
    return asset;
  }
  async listAssets(): Promise<AssetReference[]> { return this.manifest(); }
  async resolveUri(uri: string): Promise<string> {
    await this.ensureProject();
    const prefix = "scenelock://assets/";
    if (!uri.startsWith(prefix)) throw new Error("Unsupported asset URI");
    const name = uri.slice(prefix.length);
    if (!name || name !== basename(name)) throw new Error("Invalid asset URI");
    const path = resolve(this.assetsPath,name);
    if (dirname(path) !== resolve(this.assetsPath)) throw new Error("Invalid asset URI");
    const actual = await realpath(path);
    if (dirname(actual) !== await realpath(this.assetsPath)) throw new Error("Invalid asset URI");
    const info = await stat(actual);
    if (!info.isFile()) throw new Error("Project asset not found: " + uri);
    return actual;
  }
}