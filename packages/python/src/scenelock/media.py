"""Local-first content-addressed media import."""
import hashlib
import json
import mimetypes
import os
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .contracts import validate_contract

_EXT = {".png":"image",".jpg":"image",".jpeg":"image",".webp":"image",".gif":"image",
".tif":"image",".tiff":"image",".bmp":"image",".mp4":"video",".mov":"video",
".m4v":"video",".mkv":"video",".webm":"video",".avi":"video",".mxf":"video",
".wav":"audio",".mp3":"audio",".aac":"audio",".m4a":"audio",".flac":"audio",
".ogg":"audio",".pdf":"document",".txt":"document",".json":"document",
".csv":"document",".srt":"document",".vtt":"document"}

def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)

class MediaLibrary:
    """Stores imported assets under .scenelock/assets and tracks them in index.json."""
    def __init__(self, project_path: str | Path):
        self.project_path = Path(project_path).expanduser().resolve()
        self.root = self.project_path / ".scenelock"
        if not self.root.is_dir():
            raise FileNotFoundError(f"Not a SceneLock project: {self.project_path}")
        self.assets_path = self.root / "assets"
        self.manifest_path = self.assets_path / "index.json"

    def _manifest(self) -> list[dict]:
        if not self.manifest_path.exists(): return []
        value = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        if not isinstance(value, list): raise TypeError("Asset manifest must be an array")
        return value

    def import_file(self, source_path: str | Path, *, kind: str | None = None) -> dict:
        source = Path(source_path).expanduser().resolve(strict=True)
        if not source.is_file(): raise ValueError("Media source must be a regular file")
        inferred = _EXT.get(source.suffix.lower())
        asset_kind = kind or inferred
        if asset_kind not in {"image","video","audio","document"}:
            raise ValueError(f"Unsupported media type: {source.suffix or '(no extension)'}")
        if inferred and kind and inferred != kind:
            raise ValueError(f"File extension indicates {inferred}, not {kind}")
        digest = hashlib.sha256()
        with source.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024*1024), b""): digest.update(chunk)
        sha = digest.hexdigest()
        filename = sha + source.suffix.lower()
        self.assets_path.mkdir(parents=True, exist_ok=True)
        destination = self.assets_path / filename
        if not destination.exists():
            temp = destination.with_name(f".{filename}.{uuid.uuid4().hex}.tmp")
            try: shutil.copy2(source, temp); os.replace(temp, destination)
            finally: temp.unlink(missing_ok=True)
        manifest = self._manifest()
        found = next((item for item in manifest if item.get("sha256")==sha), None)
        if found: return found
        asset = {
            "id": str(uuid.uuid4()), "kind": asset_kind,
            "uri": f"scenelock://assets/{filename}",
            "mime_type": mimetypes.guess_type(source.name)[0] or "application/octet-stream",
            "sha256": sha,
            "metadata": {
                "filename": source.name, "size_bytes": source.stat().st_size,
                "imported_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00","Z"),
            },
        }
        validate_contract("AssetReference", asset)
        manifest.append(asset)
        _write_json(self.manifest_path, manifest)
        return asset

    def list_assets(self) -> list[dict]:
        return self._manifest()

    def resolve_uri(self, uri: str) -> Path:
        prefix = "scenelock://assets/"
        if not uri.startswith(prefix): raise ValueError("Unsupported asset URI")
        name = uri[len(prefix):]
        if not name or Path(name).name != name: raise ValueError("Invalid asset URI")
        path = (self.assets_path / name).resolve()
        if path.parent != self.assets_path.resolve() or not path.is_file():
            raise FileNotFoundError(f"Project asset not found: {uri}")
        return path