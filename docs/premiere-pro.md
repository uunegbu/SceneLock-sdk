# Adobe Premiere Pro integration

The repository includes a SceneLock panel for Adobe Premiere Pro using Adobe's UXP extension system.

It is an editorial hand-off tool, not a full video editor and not a replacement for Premiere.

## Implemented workflow

The panel can:

1. Import selected local media or recursively import a SceneLock assets folder.
2. Create a sequence from imported media.
3. Accept a SceneLock timeline manifest.
4. Resolve each shot to an imported Premiere project item.
5. Insert shots at requested timeline positions and video/audio tracks in one undoable transaction.
6. Export the active sequence as OpenTimelineIO (`.otio`).

All timeline changes require an explicit user action. The panel does not overwrite source media or silently modify an existing sequence.

## Timeline manifest

```json
{
  "schema_version": "1.0",
  "sequence_name": "Market Scene",
  "shots": [
    {
      "shot_id": "shot-001",
      "media": "shot-001.mp4",
      "start_seconds": 0,
      "video_track": 0,
      "audio_track": 0
    },
    {
      "shot_id": "shot-002",
      "media": "shot-002.mp4",
      "start_seconds": 8.5,
      "video_track": 0,
      "audio_track": 0
    }
  ]
}
```

Shot IDs must be unique. Timeline positions are non-negative seconds. Track indexes are zero-based. Full normalized paths are preferred when imported files share a filename.

## Install for development

1. Install Premiere Pro 26.2 or later and Adobe UXP Developer Tool.
2. Enable Premiere developer mode.
3. In UXP Developer Tool, choose **Add Plugin** and select `integrations/premiere-uxp/manifest.json`.
4. Load the plugin, open a Premiere project, and open SceneLock from the Plugins menu.

## Current boundaries

- Local media only. Hosted authentication and cloud asset downloads are not included.
- The timeline manifest is pasted into the panel. Direct import of a full Project Bundle is not implemented.
- The current manifest supports clip placement, not source in/out trims, transitions, keyframes, nested sequences, multicam edits or advanced audio mixing.
- Confirm frame rate, resolution and audio settings in Premiere.
- CI checks JavaScript syntax and manifest handling. It cannot replace an in-Premiere smoke test.

See [the integration README](../integrations/premiere-uxp/README.md) for the full manifest rules and Adobe references.
