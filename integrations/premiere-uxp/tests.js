"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const elements = new Map();
function element(id) {
  if (!elements.has(id)) elements.set(id, { value: "", textContent: "", style: {}, addEventListener() {} });
  return elements.get(id);
}
const context = {
  require(name) {
    if (name === "premierepro") return {};
    if (name === "uxp") return { storage: { localFileSystem: {} } };
    throw new Error("Unexpected module: " + name);
  },
  document: { getElementById: element },
  console,
  Set,
  Map,
  Number,
  String,
  JSON,
  Error
};
vm.createContext(context);
vm.runInContext(fs.readFileSync(__dirname + "/main.js", "utf8"), context);
const a = { item: { name: "shot.mp4" }, path: "C:\\SceneLock\\scene-a\\shot.mp4" };
const b = { item: { name: "shot.mp4" }, path: "C:\\SceneLock\\scene-b\\shot.mp4" };
assert.equal(context.normalizeMediaPath("c:/scenelock/SCENE-A/shot.mp4"), context.normalizeMediaPath(a.path));
assert.equal(context.resolveMediaReference("C:/SceneLock/scene-b/shot.mp4", [a, b]), b.item);
assert.throws(() => context.resolveMediaReference("shot.mp4", [a, b]), /Multiple imported files share the name/);
assert.equal(context.resolveMediaReference("shot.mp4", [a]), a.item);
assert.equal(context.resolveMediaReference("missing.mp4", [a]), null);
element("timeline-json").value = JSON.stringify({
  schema_version: "1.0",
  sequence_name: "Market",
  shots: [{ shot_id: "shot-1", media: "shot.mp4", start_seconds: 0 }]
});
assert.equal(context.parseTimelineManifest().shots.length, 1);
element("timeline-json").value = JSON.stringify({
  schema_version: "1.0",
  shots: [
    { shot_id: "duplicate", media: "a.mp4", start_seconds: 0 },
    { shot_id: "duplicate", media: "b.mp4", start_seconds: 1 }
  ]
});
assert.throws(() => context.parseTimelineManifest(), /Duplicate shot_id/);
console.log("Premiere UXP timeline tests passed");
