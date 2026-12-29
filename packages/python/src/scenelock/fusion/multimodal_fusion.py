"""Frame-synchronised fusion of H2-H5 scene-local observations."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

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

    def __post_init__(self) -> None:
        if not self.stream_id.strip() or isinstance(self.pts_ns, bool) or self.pts_ns < 0:
            raise TemporalFusionError("stream_id and non-negative frame PTS are required")
        if self.frame_duration_ns <= 0:
            raise TemporalFusionError("frame_duration_ns must be positive")
        if any(track.stream_id != self.stream_id or track.pts_ns != self.pts_ns for track in self.tracks):
            raise TemporalFusionError("track observations must match frame stream and PTS")
        if self.av_sync is not None and self.av_sync.stream_id != self.stream_id:
            raise TemporalFusionError("A/V sync observation belongs to another stream")


class MultimodalFusion:
    """Pure deterministic fusion; source PTS, not arrival time, is authoritative."""

    def __init__(self, *, gaze_tolerance_ms: float = 100.0) -> None:
        if gaze_tolerance_ms < 0:
            raise ValueError("gaze_tolerance_ms must be non-negative")
        self.gaze_tolerance_ns = int(gaze_tolerance_ms * 1_000_000)
        self._last_pts: dict[str, int] = {}

    def reset_stream(self, stream_id: str) -> None:
        self._last_pts.pop(stream_id, None)

    def fuse(self, frame: MultimodalFrameInput) -> MultimodalObservation:
        previous = self._last_pts.get(frame.stream_id)
        if previous is not None and frame.pts_ns < previous:
            raise TemporalFusionError("frame PTS moved backwards; reset stream epoch after a clock discontinuity")
        self._last_pts[frame.stream_id] = frame.pts_ns

        track_ids = [track.track_id for track in frame.tracks]
        if len(track_ids) != len(set(track_ids)):
            raise TemporalFusionError("duplicate track_id in one frame")
        identity_by_track: dict[str, IdentityMatch] = {}
        for match in frame.identities:
            if match.stream_id != frame.stream_id:
                raise TemporalFusionError("identity match belongs to another stream")
            if match.track_id in identity_by_track:
                raise TemporalFusionError("duplicate identity match for track")
            identity_by_track[match.track_id] = match

        gaze_by_track: dict[str, TimedGazeObservation] = {}
        for sample in frame.gazes:
            if sample.stream_id != frame.stream_id:
                raise TemporalFusionError("gaze observation belongs to another stream")
            track_id = sample.observation.track_id
            if track_id not in track_ids:
                continue
            existing = gaze_by_track.get(track_id)
            distance = abs(sample.pts_ns - frame.pts_ns)
            if distance > self.gaze_tolerance_ns:
                continue
            if existing is None or distance < abs(existing.pts_ns - frame.pts_ns):
                gaze_by_track[track_id] = sample

        speakers_by_track: dict[str, SpeakerAlignment] = {}
        offscreen: list[dict[str, object]] = []
        frame_end = frame.pts_ns + frame.frame_duration_ns
        for speaker in frame.speakers:
            if speaker.stream_id != frame.stream_id:
                raise TemporalFusionError("speaker alignment belongs to another stream")
            overlaps = speaker.start_pts_ns < frame_end and speaker.end_pts_ns > frame.pts_ns
            if not overlaps:
                continue
            if speaker.off_screen or speaker.track_id is None:
                offscreen.append({
                    "start_pts_ns": speaker.start_pts_ns,
                    "end_pts_ns": speaker.end_pts_ns,
                    "diarized_speaker_id": speaker.diarized_speaker_id,
                    "confidence": speaker.confidence,
                    "status": "off_screen_or_unbound",
                })
                continue
            if speaker.track_id not in track_ids:
                continue
            current = speakers_by_track.get(speaker.track_id)
            if current is None or speaker.confidence > current.confidence:
                speakers_by_track[speaker.track_id] = speaker

        people: list[PersonTemporalState] = []
        for track in frame.tracks:
            identity = identity_by_track.get(track.track_id)
            if identity is None:
                status, identity_confidence, global_id = IdentityStatus.UNKNOWN, 0.0, None
            else:
                status = identity.status
                identity_confidence = identity.confidence
                global_id = identity.global_person_id if status == IdentityStatus.CONFIRMED else None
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
            if gaze_sample is not None:
                evidence.append(gaze_sample.observation.confidence)
            if speaker is not None:
                evidence.append(speaker.confidence)
            temporal_confidence = sum(evidence) / len(evidence)
            people.append(PersonTemporalState(
                track_id=track.track_id,
                person_id=track.person_id,
                global_person_id=global_id,
                identity_status=status,
                identity_confidence=identity_confidence,
                bbox_xyxy=track.bbox_xyxy,
                detection_confidence=track.detection_confidence,
                tracking_confidence=track.tracking_confidence,
                track_lifecycle=track.lifecycle,
                gaze=gaze,
                active_speaker=speaker_data,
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
            stream_id=frame.stream_id,
            pts_ns=frame.pts_ns,
            people=tuple(people),
            offscreen_speakers=tuple(offscreen),
            av_sync=sync,
        )
