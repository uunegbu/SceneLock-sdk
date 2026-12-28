# SceneLock for Adobe Premiere Pro (UXP)

This is the first functional UXP panel integration for SceneLock. It targets Premiere Pro 26.2+ because it uses the OpenTimelineIO sequence export API introduced in that release.

## Implemented panel actions

1. Import selected local media files or recursively import supported media from a selected SceneLock assets folder (for example, the project's .scenelock/assets directory) into the active Premiere project.
2. Create a sequence from the first imported media item.
3. Place the first imported clip at a chosen start time and video track using Premiere's undoable sequence-editor transaction.
4. Export the active sequence as OpenTimelineIO (.otio).

The plugin does not modify source media or the SceneLock project. Timeline changes are explicit user actions and are saved to the active Premiere project.

## Install for development

1. Install Premiere Pro 26.2 or later.
2. Install Adobe UXP Developer Tool.
3. In UXP Developer Tool, choose Add Plugin, select this folder's manifest.json, then load the plugin into Premiere Pro.
4. Open a Premiere project and show the SceneLock panel from the Plugins menu.

## Current boundaries

- The initial panel imports local media selected by the user. It does not yet authenticate to a hosted SceneLock service or download cloud assets.
- Sequence creation uses the first imported clip as the sequence reference. Sequence presets and frame-rate selection are future enhancements.
- Clip placement currently inserts the first imported clip at the requested start time and video track. It does not yet parse a full SceneLock edit decision list.
- Timeline export uses Premiere's OpenTimelineIO exporter. It exports the active sequence, not a SceneLock project bundle.
- Adobe host APIs require in-application testing. CI can validate the manifest and JavaScript syntax but cannot simulate Premiere's timeline engine.

## Adobe API references

- https://developer.adobe.com/premiere/uxp/ppro-reference/classes/project
- https://developer.adobe.com/premiere/uxp/ppro-reference/classes/sequenceeditor
- https://developer.adobe.com/premiere/uxp/ppro-reference/classes/ticktime
- https://developer.adobe.com/premiere/uxp/ppro-reference/classes/projectconverter
