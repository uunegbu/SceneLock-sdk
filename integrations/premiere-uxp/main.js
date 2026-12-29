/* SceneLock Premiere Pro UXP panel. Timeline changes require explicit user actions. */
const ppro = require("premierepro");
const uxp = require("uxp");
const fs = uxp.storage.localFileSystem;
let importedItems = [];
let importedMediaRecords = [];
let activeSequence = null;

function status(message, isError = false) {
  const node = document.getElementById("status");
  node.textContent = message;
  node.style.color = isError ? "#ff8b8b" : "#d8b86a";
}
async function activeProject() {
  const project = await ppro.Project.getActiveProject();
  if (!project) throw new Error("Open a Premiere Pro project first.");
  return project;
}
async function collectClipItems(folder, output = []) {
  const items = await folder.getItems();
  for (const item of items) {
    try {
      const clip = ppro.ClipProjectItem.cast(item);
      const path = await clip.getMediaFilePath();
      if (path) output.push({ item: clip, path });
    } catch (_) {
      try { await collectClipItems(ppro.FolderItem.cast(item), output); }
      catch (_) { /* Non-folder project item. */ }
    }
  }
  return output;
}
async function importPaths(paths) {
  if (!paths.length) throw new Error("No supported media files were found.");
  const project = await activeProject();
  const root = await project.getRootItem();
  const imported = await project.importFiles(paths, true, root, false);
  if (!imported) throw new Error("Premiere could not import the selected media.");
  const allItems = await collectClipItems(root);
  const records = paths.map(path => {
    const normalized = normalizeMediaPath(path);
    const matches = allItems.filter(entry => normalizeMediaPath(entry.path) === normalized);
    if (matches.length !== 1) {
      throw new Error(matches.length === 0
        ? "Premiere did not expose the imported media path: " + path
        : "Premiere returned multiple project items for: " + path);
    }
    return { item: matches[0].item, path: matches[0].path };
  });
  importedMediaRecords = records;
  importedItems = records.map(record => record.item);
  document.getElementById("media-count").textContent = importedItems.length + " media item(s) ready in the Premiere project.";
  status("Imported and matched " + importedItems.length + " SceneLock media item(s).");
}
async function importMedia() {
  const files = await fs.getFileForOpening({ allowMultiple: true });
  if (!files || files.length === 0) return;
  await importPaths(files.map(file => file.nativePath));
}
async function collectMediaFiles(folder, output = []) {
  const supported = /\.(mp4|mov|mxf|avi|mkv|webm|wav|mp3|aac|m4a|jpg|jpeg|png|tif|tiff)$/i;
  for (const entry of await folder.getEntries()) {
    if (entry.isFile && supported.test(entry.name)) output.push(entry.nativePath);
    else if (entry.isFolder) await collectMediaFiles(entry, output);
  }
  return output;
}
async function importSceneLockFolder() {
  const folder = await fs.getFolder();
  if (!folder) return;
  const paths = await collectMediaFiles(folder);
  await importPaths(paths);
}
async function createSequence() {
  if (importedItems.length === 0) throw new Error("Import media before creating a sequence.");
  const project = await activeProject();
  const name = document.getElementById("sequence-name").value.trim() || "SceneLock Sequence";
  const root = await project.getRootItem();
  activeSequence = await project.createSequenceFromMedia(name, importedItems, root);
  if (!activeSequence) throw new Error("Premiere could not create the sequence.");
  await project.setActiveSequence(activeSequence);
  document.getElementById("sequence-state").textContent = "Created: " + activeSequence.name + " with " + importedItems.length + " imported media item(s).";
  status("Sequence created using all imported media. Use the timeline placement controls to arrange shots.");
}

function normalizeMediaPath(value) {
  return String(value).replace(/\\\\/g, "/").replace(/\\/+$/, "").toLowerCase();
}
function resolveMediaReference(media, records) {
  const requested = normalizeMediaPath(media);
  const exact = records.filter(record => normalizeMediaPath(record.path) === requested);
  if (exact.length === 1) return exact[0].item;
  if (exact.length > 1) throw new Error("Ambiguous media path in Premiere project: " + media);
  const basename = requested.split("/").pop();
  const matches = records.filter(record => normalizeMediaPath(record.path).split("/").pop() === basename);
  if (matches.length === 1) return matches[0].item;
  if (matches.length > 1) throw new Error("Multiple imported files share the name " + basename + ". Use the full media path in the timeline manifest.");
  return null;
}

function parseTimelineManifest() {
  const raw = document.getElementById("timeline-json").value.trim();
  if (!raw) throw new Error("Paste a SceneLock timeline manifest first.");
  let manifest;
  try { manifest = JSON.parse(raw); } catch (_) { throw new Error("Timeline manifest must be valid JSON."); }
  if (!manifest || manifest.schema_version !== "1.0" || !Array.isArray(manifest.shots) || !manifest.shots.length) {
    throw new Error("Expected schema_version 1.0 and a non-empty shots array.");
  }
  const ids = new Set();
  const shots = manifest.shots.map((shot, index) => {
    if (!shot || typeof shot.shot_id !== "string" || !shot.shot_id.trim() ||
        typeof shot.media !== "string" || !shot.media.trim()) throw new Error("Shot " + (index + 1) + " requires shot_id and media.");
    if (ids.has(shot.shot_id)) throw new Error("Duplicate shot_id: " + shot.shot_id);
    ids.add(shot.shot_id);
    const start = Number(shot.start_seconds);
    const video = shot.video_track === undefined ? 0 : Number(shot.video_track);
    const audio = shot.audio_track === undefined ? 0 : Number(shot.audio_track);
    if (!Number.isFinite(start) || start < 0 || !Number.isInteger(video) || video < 0 ||
        !Number.isInteger(audio) || audio < 0) throw new Error("Invalid timing or track index for " + shot.shot_id);
    return { shot_id: shot.shot_id, media: shot.media, start_seconds: start, video_track: video, audio_track: audio };
  });
  return { sequence_name: String(manifest.sequence_name || "SceneLock Sequence"), shots };
}
async function buildTimelineFromManifest() {
  if (!importedItems.length) throw new Error("Import SceneLock media before building the timeline.");
  const manifest = parseTimelineManifest();
  const resolved = manifest.shots.map(shot => {
    const item = resolveMediaReference(shot.media, importedMediaRecords);
    if (!item) throw new Error("Missing imported media for " + shot.shot_id + ": " + shot.media);
    return { shot, item };
  }).sort((a, b) => a.shot.start_seconds - b.shot.start_seconds);
  const project = await activeProject();
  activeSequence = await project.createSequence(manifest.sequence_name);
  if (!activeSequence) throw new Error("Premiere could not create the sequence.");
  await project.setActiveSequence(activeSequence);
  const editor = ppro.SequenceEditor.getEditor(activeSequence);
  project.lockedAccess(() => {
    project.executeTransaction(compound => {
      for (const entry of resolved) {
        compound.addAction(editor.createInsertProjectItemAction(
          entry.item, ppro.TickTime.createWithSeconds(entry.shot.start_seconds),
          entry.shot.video_track, entry.shot.audio_track, false
        ));
      }
    }, "Build SceneLock timeline");
  });
  await project.save();
  document.getElementById("sequence-state").textContent = "Created: " + manifest.sequence_name + " (" + resolved.length + " shots)";
  status("Placed " + resolved.length + " shots. Review the sequence and resolve any editorial overlaps.");
}

async function placeClip() {
  if (importedItems.length === 0) throw new Error("Import media before placing a clip.");
  const project = await activeProject();
  const sequence = activeSequence || await project.getActiveSequence();
  if (!sequence) throw new Error("Create or open a sequence first.");
  const start = Number(document.getElementById("start-seconds").value);
  const track = Number(document.getElementById("video-track").value);
  if (!Number.isFinite(start) || start < 0 || !Number.isInteger(track) || track < 0) {
    throw new Error("Enter a valid start time and zero-based video track.");
  }
  const editor = ppro.SequenceEditor.getEditor(sequence);
  const time = ppro.TickTime.createWithSeconds(start);
  project.lockedAccess(() => {
    const action = editor.createInsertProjectItemAction(importedItems[0], time, track, 0, false);
    project.executeTransaction(compound => { compound.addAction(action); }, "Place SceneLock media");
  });
  await project.save();
  status("Placed " + importedItems[0].name + " at " + start + " seconds.");
}
async function exportTimeline() {
  const project = await activeProject();
  const sequence = activeSequence || await project.getActiveSequence();
  if (!sequence) throw new Error("Create or open a sequence before exporting.");
  const destination = await fs.getFileForSaving("SceneLock-timeline.otio", { types: ["otio"] });
  if (!destination) return;
  const exported = await ppro.ProjectConverter.exportAsOpenTimelineIO(sequence, destination.nativePath);
  if (!exported) throw new Error("Premiere could not export the timeline.");
  status("Timeline exported: " + destination.name);
}
function bind(id, action) {
  const button = document.getElementById(id);
  button.addEventListener("click", async () => {
    button.disabled = true;
    try { await action(); }
    catch (error) { status(error && error.message ? error.message : String(error), true); }
    finally { button.disabled = false; }
  });
}
bind("import-media", importMedia);
bind("import-assets-folder", importSceneLockFolder);
bind("create-sequence", createSequence);
bind("build-timeline", buildTimelineFromManifest);
bind("place-clip", placeClip);
bind("export-timeline", exportTimeline);
