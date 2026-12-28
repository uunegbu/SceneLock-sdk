# M6: Continuity Pipeline Requirements

**Status:** Planned. This records required acceptance scope; no M6 implementation is included in M5.

## Market-scene continuity

Example: Maya is speaking with John in a crowded market. The first approved establishing shot defines the scene population and spatial layout. Subsequent shots must preserve every background person and their intended positions unless an explicit, approved story or staging change says otherwise.

M6 must deliver:

1. **Scene population registry:** track every visible character, extra, and relevant background entity, not only dialogue participants.
2. **Persistent spatial anchors:** record each entity's position/zone, orientation, depth/layer, and relation to fixed landmarks or other entities.
3. **Shot coverage rules:** distinguish entities expected to remain visible, intentionally off-camera, occluded, or allowed to enter/exit.
4. **Continuity constraints:** carry forward identity, appearance, clothing, props, and staging from the approved scene baseline.
5. **Explicit transitions:** movement, entrance, exit, crowd changes, and repositioning require declared shot intent or an approved state transition.
6. **Observed-state validation:** compare generated/imported footage against the scene baseline and report missing, duplicated, substituted, or displaced people.
7. **Evidence and review:** preserve frame/time evidence and require human approval for consequential canonical-state changes.

## Acceptance scenario

Given an approved market establishing shot with Maya, John, and registered background extras:

- A reverse angle or close-up may change camera framing, but must not silently rewrite scene population or staging.
- People outside the current frame remain part of canonical scene state.
- Background people must not be replaced by different identities or randomly repositioned when they reappear.
- Intentional crowd motion is allowed only when specified, with bounded movement and timing.
- A person may be absent from a frame because of framing or occlusion without being deleted from the scene.
- The continuity report must flag unexplained disappearance, duplication, identity drift, or position drift.
- A passing report must be supported by observed evidence; prompt text alone is not proof that generated footage complied.

This is broader than prompt compilation. It needs scene-level state, shot-to-shot tracking, media observation, and continuity evaluation. M6 must deliver it end to end.