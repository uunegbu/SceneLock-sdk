/* SceneLock Premiere Pro UXP panel. Timeline changes require explicit user actions. */
const ppro = require("premierepro");
const uxp = require("uxp");
const fs = uxp.storage.localFileSystem;
let importedItems = [];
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
  importedItems = paths.map(path => {
    const match = allItems.find(item => item.path === path);
    return match ? match.item : null;
  }).filter(Boolean);
  document.getElementById("media-count").textContent = importedItems.length + " media item(s) ready in the Premiere project.";
  status("Imported " + importedItems.length + " SceneLock media item(s).");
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
  activeSequence = await project.createSequenceFromMedia(name, importedItems.map(entry => entry.item), root);
  if (!activeSequence) throw new Error("Premiere could not create the sequence.");
  await project.setActiveSequence(activeSequence);
  document.getElementById("sequence-state").textContent = "Created: " + activeSequence.name + " with " + importedItems.length + " imported media item(s).";
  status("Sequence created using all imported media. Use the timeline placement controls to arrange shots.");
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
bind("place-clip", placeClip);
bind("export-timeline", exportTimeline);
