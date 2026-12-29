"""Frame-synchronised fusion of H2-H5 scene-local observations."""
from __future__ import annotations

import math
from dataclasses import dataclass

from ..audio.active_speaker import SpeakerAlignment
from .identity_binding import IdentityMatch, IdentityStatus
from .temporal_state import (
    AVSyncObservation,
    MultimodalObservation,
    PersonTemporalState,
    TemporalFusionError,
    TimedGazeObservation,
    TrackObservation,
)


@dataclass(frozen=True, slots=True)
class MultimodalFrameInput:
    stream_id: str
    pts_ns: int
    tracks: tuple[TrackObservation, ...]
    identities: tuple[IdentityMatch, ...] = ()
    gazes: tuple[TimedGazeObservation, ...] = ()
    speakers: tuple[SpeakerAlignment, ...] = ()
    av_sync: AVSyncObservation | None = None
    frame_duration_ns: int = 33_333_333
    scene_cut: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.stream_id, str) or not self.stream_id.strip():
            raise TemporalFusionError("stream_id is required")
        if isinstance(self.pts_ns, bool) or not isinstance(self.pts_ns, int) or self.pts_ns < 0:
            raise TemporalFusionError("frame PTS must be a non-negative integer")
        if not isinstance(self.scene_cut, bool):
            raise TemporalFusionError("scene_cut must be a boolean")
        if isinstance(self.frame_duration_ns, bool) or not isinstance(self.frame_duration_ns, int) or self.frame_duration_ns <= 0:
            raise TemporalFusionError("frame_duration_ns must be a positive integer")
        if any(track.stream_id != self.stream_id or track.pts_ns != self.pts_ns for track in self.tracks):
            raise TemporalFusionError("track observations must match frame stream and PTS")
        if self.av_sync is not None and self.av_sync.stream_id != self.stream_id:
            raise TemporalFusionError("A/V sync observation belongs to another stream")


class MultimodalFusion:
    """Pure deterministic fusion; source PTS, not arrival time, is authoritative."""

    def __init__(self, *, gaze_tolerance_ms: float = 100.0, identity_tolerance_ms: float = 100.0) -> None:
        if isinstance(gaze_tolerance_ms, bool) or not math.isfinite(gaze_tolerance_ms) or gaze_tolerance_ms < 0:
            raise ValueError("gaze_tolerance_ms must be finite and non-negative")
        if isinstance(identity_tolerance_ms, bool) or not math.isfinite(identity_tolerance_ms) or identity_tolerance_ms < 0:
            raise ValueError("identity_tolerance_ms must be finite and non-negative")
        self.gaze_tolerance_ns = int(gaze_tolerance_ms * 1_000_000)
        self.identity_tolerance_ns = int(identity_tolerance_ms * 1_000_000)
        self._last_pts: dict[str, int] = {}

    def reset_stream(self, stream_id: str) -> None:
        self._last_pts.pop(stream_id, None)

    def fuse(self, frame: MultimodalFrameInput) -> MultimodalObservation:
        previous = self._last_pts.get(frame.stream_id)
        if previous is not None and frame.pts_ns < previous:
            raise TemporalFusionError("frame PTS moved backwards; reset stream epoch after a clock discontinuity")
        self._last_pts[frame.stream_id] = frame.pts_ns

        track_by_id = {track.track_id: track for track in frame.tracks}
        if len(track_by_id) != len(frame.tracks):
            raise TemporalFusionError("duplicate track_id in one frame")

        identity_by_track: dict[str, IdentityMatch] = {}
        for match in frame.identities:
            if match.stream_id != frame.stream_id:
                raise TemporalFusionError("identity match belongs to another stream")
            if match.track_id not in track_by_id:
                continue
            if abs(match.pts_ns - frame.pts_ns) > self.identity_tolerance_ns:
                continue
            if match.track_id in identity_by_track:
                raise TemporalFusionError("duplicate in-window identity match for track")
            identity_by_track[match.track_id] = match

        gaze_by_track: dict[str, TimedGazeObservation] = {}
        for sample in frame.gazes:
            if sample.stream_id != frame.stream_id:
                raise TemporalFusionError("gaze observation belongs to another stream")
            track = track_by_id.get(sample.observation.track_id)
            if track is None:
                continue
            if track.person_id is not None and track.person_id != sample.observation.person_id:
                continue
            distance = abs(sample.pts_ns - frame.pts_ns)
            if distance > self.gaze_tolerance_ns:
                continue
            existing = gaze_by_track.get(track.track_id)
            if existing is None or distance < abs(existing.pts_ns - frame.pts_ns):
                gaze_by_track[track.track_id] = sample

        speakers_by_track: dict[str, SpeakerAlignment] = {}
        offscreen: list[dict[str, object]] = []
        frame_end = frame.pts_ns + frame.frame_duration_ns
        for speaker in frame.speakers:
            if speaker.stream_id != frame.stream_id:
                raise TemporalFusionError("speaker alignment belongs to another stream")
            overlaps = speaker.start_pts_ns < frame_end and speaker.end_pts_ns > frame.pts_ns
            if not overlaps:
                continue
            unbound_reason = None
            if speaker.off_screen:
                unbound_reason = "off_screen"
            elif speaker.track_id is None:
                unbound_reason = "unbound"
            else:
                track = track_by_id.get(speaker.track_id)
                if track is None:
                    unbound_reason = "track_not_in_frame"
                elif track.person_id is not None and speaker.person_id != track.person_id:
                    unbound_reason = "person_id_mismatch"
            if unbound_reason is not None:
                offscreen.append({
                    "start_pts_ns": speaker.start_pts_ns,
                    "end_pts_ns": speaker.end_pts_ns,
                    "diarized_speaker_id": speaker.diarized_speaker_id,
                    "confidence": speaker.confidence,
                    "status": "off_screen_or_unbound",
                    "reason": unbound_reason,
                })
                continue
            track = track_by_id[speaker.track_id]
            current = speakers_by_track.get(speaker.track_id)
            if current is None or speaker.confidence > current.confidence:
                speakers_by_track[speaker.track_id] = speaker

        people: list[PersonTemporalState] = []
        for track in frame.tracks:
            identity = identity_by_track.get(track.track_id)
            if identity is None:
                status, identity_confidence = IdentityStatus.UNKNOWN, 0.0
                global_id = entity_id = candidate_global_id = candidate_entity_id = reason = None
                second_best = None
            else:
                status, identity_confidence = identity.status, identity.confidence
                global_id = identity.global_person_id if status == IdentityStatus.CONFIRMED else None
                entity_id = identity.entity_id if status == IdentityStatus.CONFIRMED else None
                candidate_global_id = identity.candidate_global_person_id
                candidate_entity_id = identity.candidate_entity_id
                reason, second_best = identity.reason, identity.second_best_confidence

            gaze_sample = gaze_by_track.get(track.track_id)
            gaze = None
            if gaze_sample is not None:
                gaze = gaze_sample.observation.to_dict()
                gaze["pts_ns"] = gaze_sample.pts_ns
            speaker = speakers_by_track.get(track.track_id)
            speaker_data = None
            if speaker is not None:
                speaker_data = {
                    "start_pts_ns": speaker.start_pts_ns,
                    "end_pts_ns": speaker.end_pts_ns,
                    "confidence": speaker.confidence,
                    "diarized_speaker_id": speaker.diarized_speaker_id,
                }
            evidence = [track.detection_confidence, track.tracking_confidence]
            if gaze_sample is not None and gaze_sample.observation.valid:
                evidence.append(gaze_sample.observation.confidence)
            if speaker is not None:
                evidence.append(speaker.confidence)
            temporal_confidence = sum(evidence) / len(evidence)
            people.append(PersonTemporalState(
                track_id=track.track_id, person_id=track.person_id,
                global_person_id=global_id, entity_id=entity_id,
                identity_status=status, identity_confidence=identity_confidence,
                candidate_global_person_id=candidate_global_id,
                candidate_entity_id=candidate_entity_id,
                second_best_identity_confidence=second_best, identity_reason=reason,
                bbox_xyxy=track.bbox_xyxy,
                detection_confidence=track.detection_confidence,
                tracking_confidence=track.tracking_confidence,
                track_lifecycle=track.lifecycle, missed_frames=track.missed_frames,
                gaze=gaze, active_speaker=speaker_data,
                temporal_confidence=temporal_confidence,
            ))

        sync = None
        if frame.av_sync is not None:
            sync = {
                "offset_ns": frame.av_sync.offset_ns,
                "tolerance_ms": frame.av_sync.tolerance_ms,
                "sample_count": frame.av_sync.sample_count,
                "status": frame.av_sync.status.value,
            }
        return MultimodalObservation(
            stream_id=frame.stream_id, pts_ns=frame.pts_ns,
            people=tuple(people), offscreen_speakers=tuple(offscreen),
            av_sync=sync, scene_cut=frame.scene_cut,
        )
