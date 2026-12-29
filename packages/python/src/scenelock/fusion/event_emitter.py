"""Deterministic lifecycle and multimodal transition events."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .identity_binding import IdentityStatus
from .temporal_state import MultimodalObservation


@dataclass(frozen=True, slots=True)
class FusionEvent:
    event_type: str
    stream_id: str
    pts_ns: int
    track_id: str | None
    payload: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_type": self.event_type, "stream_id": self.stream_id,
            "pts_ns": self.pts_ns, "track_id": self.track_id,
            "payload": dict(self.payload),
        }


class FusionEventEmitter:
    """Emit lifecycle and modality transitions without changing project state."""

    def __init__(self, *, lost_after_frames: int = 1) -> None:
        if isinstance(lost_after_frames, bool) or not isinstance(lost_after_frames, int) or lost_after_frames < 1:
            raise ValueError("lost_after_frames must be positive")
        self.lost_after_frames = lost_after_frames
        self._previous: dict[str, dict[str, dict[str, Any]]] = {}
        self._last_pts: dict[str, int] = {}
        self._missed: dict[str, dict[str, int]] = {}
        self._sync_status: dict[str, str | None] = {}
        self._offscreen_active: dict[str, dict[str, dict[str, Any]]] = {}

    def reset_stream(self, stream_id: str) -> None:
        self._previous.pop(stream_id, None)
        self._last_pts.pop(stream_id, None)
        self._missed.pop(stream_id, None)
        self._sync_status.pop(stream_id, None)
        self._offscreen_active.pop(stream_id, None)

    def emit(self, observation: MultimodalObservation) -> tuple[FusionEvent, ...]:
        previous_pts = self._last_pts.get(observation.stream_id)
        if previous_pts is not None and observation.pts_ns < previous_pts:
            raise ValueError("event PTS moved backwards; reset stream epoch after clock discontinuity")
        self._last_pts[observation.stream_id] = observation.pts_ns
        previous = self._previous.setdefault(observation.stream_id, {})
        missed = self._missed.setdefault(observation.stream_id, {})
        events: list[FusionEvent] = []
        offscreen_previous = self._offscreen_active.setdefault(observation.stream_id, {})
        if observation.scene_cut:
            for speaker in offscreen_previous.values():
                events.append(FusionEvent("speaker.unbound.ended", observation.stream_id,
                                          observation.pts_ns, None, {**speaker, "reason": "scene_cut"}))
            offscreen_previous.clear()
            for track_id in sorted(previous):
                if previous[track_id].get("active_speaker") is not None:
                    events.append(FusionEvent("speaker.ended", observation.stream_id,
                                              observation.pts_ns, track_id, {"reason": "scene_cut"}))
                events.append(FusionEvent("person.left", observation.stream_id,
                                          observation.pts_ns, track_id, {"reason": "scene_cut"}))
            previous.clear()
            missed.clear()
            events.append(FusionEvent("scene.cut", observation.stream_id,
                                      observation.pts_ns, None, {}))
        all_current = {person.track_id: person.to_dict() for person in observation.people}
        current = {
            track_id: person for track_id, person in all_current.items()
            if not (person["track_lifecycle"] == "lost"
                    and person["missed_frames"] >= self.lost_after_frames)
        }
        for track_id, person in current.items():
            old = previous.get(track_id)
            if old is None:
                events.append(FusionEvent("person.entered", observation.stream_id,
                                          observation.pts_ns, track_id,
                                          {"person_id": person["person_id"]}))
            identity = person["identity"]
            if identity["status"] == IdentityStatus.CANDIDATE.value and (
                old is None or old["identity"] != identity
            ):
                events.append(FusionEvent("identity.candidate", observation.stream_id,
                                          observation.pts_ns, track_id, identity))
            if identity["status"] == IdentityStatus.CONFIRMED.value and (
                old is None or old["identity"] != identity
            ):
                events.append(FusionEvent("identity.confirmed", observation.stream_id,
                                          observation.pts_ns, track_id, identity))
            old_target = ((old or {}).get("gaze") or {}).get("gaze_target_id")
            new_target = (person.get("gaze") or {}).get("gaze_target_id")
            if new_target != old_target and new_target is not None:
                events.append(FusionEvent("gaze.target_changed", observation.stream_id,
                                          observation.pts_ns, track_id,
                                          {"from": old_target, "to": new_target}))
            old_speaker = (old or {}).get("active_speaker") is not None
            new_speaker = person.get("active_speaker") is not None
            if new_speaker and not old_speaker:
                events.append(FusionEvent("speaker.started", observation.stream_id,
                                          observation.pts_ns, track_id,
                                          person["active_speaker"]))
            elif old_speaker and not new_speaker:
                events.append(FusionEvent("speaker.ended", observation.stream_id,
                                          observation.pts_ns, track_id, {}))
            if old is not None and old != person:
                events.append(FusionEvent("person.updated", observation.stream_id,
                                          observation.pts_ns, track_id, {
                                              "temporal_confidence": person["temporal_confidence"],
                                          }))

        gone = set(previous) - set(current)
        for track_id in sorted(gone):
            lost_state = all_current.get(track_id)
            if lost_state is not None:
                count = lost_state["missed_frames"]
            else:
                count = missed.get(track_id, 0) + 1
            if count >= self.lost_after_frames:
                old_state = previous[track_id]
                if old_state.get("active_speaker") is not None:
                    events.append(FusionEvent("speaker.ended", observation.stream_id,
                                              observation.pts_ns, track_id, {"reason": "track_left"}))
                events.append(FusionEvent("person.left", observation.stream_id,
                                          observation.pts_ns, track_id, {}))
                previous.pop(track_id, None)
                missed.pop(track_id, None)
            else:
                missed[track_id] = count
                current[track_id] = previous[track_id]
        for track_id in all_current:
            missed.pop(track_id, None)

        offscreen_current = {
            f"{speaker.get('diarized_speaker_id') or 'unknown'}:{speaker['start_pts_ns']}": speaker
            for speaker in observation.offscreen_speakers
        }
        for key, speaker in offscreen_current.items():
            if key not in offscreen_previous:
                events.append(FusionEvent("speaker.unbound.started", observation.stream_id,
                                          observation.pts_ns, None, speaker))
        for key, speaker in offscreen_previous.items():
            if key not in offscreen_current:
                events.append(FusionEvent("speaker.unbound.ended", observation.stream_id,
                                          observation.pts_ns, None, speaker))
        self._offscreen_active[observation.stream_id] = offscreen_current

        sync_status = (observation.av_sync or {}).get("status")
        previous_sync = self._sync_status.get(observation.stream_id)
        if sync_status == "drifted" and previous_sync != "drifted":
            events.append(FusionEvent("av_sync.drifted", observation.stream_id,
                                      observation.pts_ns, None, observation.av_sync or {}))
        if sync_status == "within_tolerance" and previous_sync == "drifted":
            events.append(FusionEvent("av_sync.recovered", observation.stream_id,
                                      observation.pts_ns, None, observation.av_sync or {}))
        self._sync_status[observation.stream_id] = sync_status
        self._previous[observation.stream_id] = current
        return tuple(events)
