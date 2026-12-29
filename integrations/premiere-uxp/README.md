# SceneLock for Adobe Premiere Pro (UXP)

The SceneLock UXP panel imports approved local media, creates a Premiere sequence, assembles a multi-shot timeline from a SceneLock manifest, and exports an editable OpenTimelineIO file.

## Implemented actions

1. Import selected local media or recursively import media from a SceneLock assets folder.
2. Create a sequence from the imported media.
3. Paste a SceneLock timeline manifest and resolve each shot to an imported media filename.
4. Insert all referenced shots at their requested timeline positions and video/audio tracks in one undoable Premiere transaction.
5. Manually place the first imported clip when needed.
6. Export the active sequence as OpenTimelineIO (.otio).

All timeline changes require an explicit user action. The panel does not overwrite source media or silently change an existing sequence.

## Manifest format

Version `1.0`:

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

- `shot_id` must be unique.
- `media` is matched first by normalized full path, then by case-insensitive filename when that filename is unique. If multiple imported files share a filename, provide the full media path.
- `start_seconds` is a non-negative timeline position.
- `video_track` and `audio_track` are zero-based track indexes and default to zero.
- Shots are inserted in ascending start-time order. Requested overlaps are retained; review them in Premiere before delivery.

## Media matching and safety\n\nThe importer verifies that every selected file resolves to exactly one Premiere project item before marking the import complete. Timeline manifests resolve exact normalized paths first. Filename-only references are accepted only when unambiguous, preventing two different shots with the same filename from being silently swapped.\n\nThe CI suite runs JavaScript syntax validation and focused tests for path normalization, duplicate filename handling, missing media, and manifest validation. These tests do not replace an in-Premiere smoke test.\n\n## Development install

1. Install Premiere Pro 26.2 or later and Adobe UXP Developer Tool.
2. Enable Premiere developer mode.
3. In UXP Developer Tool, select **Add Plugin** and choose this folder's `manifest.json`.
4. Load the plugin, open a Premiere project, and show SceneLock from the Plugins menu.

## Known boundaries

- This version imports local files only. Hosted SceneLock authentication and cloud asset download are not included.
- The timeline manifest is pasted into the panel. Direct project-bundle import and richer metadata round-trip remain future work.
- The current manifest supports file-level clip placement, not source in/out trims, transitions, keyframes, nested sequences, multicam edits, or advanced audio mixing.
- Sequence settings are derived from imported media. Confirm frame rate, resolution, and audio configuration in Premiere.
- OpenTimelineIO export exports the active sequence, not a full SceneLock project archive.
- Adobe host APIs require an in-Premiere smoke test. CI checks manifest structure and JavaScript syntax but cannot emulate Premiere's timeline engine.

## Adobe references

- [Premiere UXP overview](https://developer.adobe.com/premiere/uxp/ppro-reference/)
- [Project API](https://developer.adobe.com/premiere/uxp/ppro-reference/classes/project)
- [SequenceEditor API](https://developer.adobe.com/premiere/uxp/ppro-reference/classes/sequenceeditor)
- [TickTime API](https://developer.adobe.com/premiere/uxp/ppro-reference/classes/ticktime)
- [ProjectConverter API](https://developer.adobe.com/premiere/uxp/ppro-reference/classes/projectconverter)
