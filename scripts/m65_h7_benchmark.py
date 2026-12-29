#!/usr/bin/env python3
"""Deterministic local CPU acceptance benchmark for H2 tracking + H6 fusion.

This synthetic profile is a CI regression signal, not a substitute for a
hardware benchmark using the application's own local detector/model weights.
"""
from __future__ import annotations

import argparse
import json
import math
import resource
import statistics
import time

from scenelock.fusion.multimodal_fusion import MultimodalFrameInput, MultimodalFusion
from scenelock.fusion.temporal_state import TrackObservation
from scenelock.tracking import BoundingBox, IoUTracker, PersonDetection


def percentile(values: list[float], quantile: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = min(len(ordered) - 1, math.ceil(quantile * len(ordered)) - 1)
    return ordered[index]


def run(frames: int, streams: int, tracks_per_stream: int, drop_every: int) -> dict[str, object]:
    trackers = {f"camera-{index}": IoUTracker(min_hits=1) for index in range(streams)}
    fusions = {key: MultimodalFusion() for key in trackers}
    detections = [
        PersonDetection(BoundingBox(i * 100.0 + 10, 10, i * 100.0 + 50, 90), 0.98)
        for i in range(tracks_per_stream)
    ]
    latencies_ms: list[float] = []
    expected_ids: dict[tuple[str, int], int] = {}
    observed_people = 0
    switches = 0
    process_start = time.process_time()
    wall_start = time.perf_counter()

    for frame_index in range(frames):
        if drop_every and (frame_index + 1) % drop_every == 0:
            continue
        pts_ns = frame_index * 33_333_333
        for stream_id, tracker in trackers.items():
            started = time.perf_counter_ns()
            tracks = tracker.update(detections, pts_ns)
            observations = []
            for index, track in enumerate(tracks):
                key = (stream_id, index)
                prior = expected_ids.setdefault(key, track.track_id)
                if prior != track.track_id:
                    switches += 1
                    expected_ids[key] = track.track_id
                observed_people += 1
                observations.append(TrackObservation(
                    stream_id=stream_id,
                    track_id=str(track.track_id),
                    pts_ns=pts_ns,
                    bbox_xyxy=(track.bbox.x1, track.bbox.y1, track.bbox.x2, track.bbox.y2),
                    detection_confidence=track.confidence,
                    tracking_confidence=track.confidence,
                    lifecycle=track.lifecycle.value,
                    person_id=f"local-{track.track_id}",
                    missed_frames=track.missed_frames,
                ))
            fusions[stream_id].fuse(MultimodalFrameInput(
                stream_id=stream_id,
                pts_ns=pts_ns,
                tracks=tuple(observations),
            ))
            latencies_ms.append((time.perf_counter_ns() - started) / 1_000_000)

    elapsed = max(time.perf_counter() - wall_start, 1e-9)
    cpu_seconds = time.process_time() - process_start
    max_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    rss_mb = max_rss / 1024 if max_rss > 10_000 else max_rss / (1024 * 1024)
    total_updates = (frames - (frames // drop_every if drop_every else 0)) * streams
    updates_per_stream_second = total_updates / elapsed / streams
    p95_ms = percentile(latencies_ms, 0.95)
    return {
        "profile": "synthetic_cpu",
        "frames_per_stream": frames,
        "streams": streams,
        "tracks_per_stream": tracks_per_stream,
        "drop_every_nth_frame": drop_every,
        "processed_stream_frame_updates": total_updates,
        "updates_per_second_per_stream": round(updates_per_stream_second, 2),
        "p95_frame_pipeline_latency_ms": round(p95_ms, 3),
        "mean_frame_pipeline_latency_ms": round(statistics.fmean(latencies_ms), 3),
        "synthetic_track_switch_rate": round(switches / max(observed_people, 1), 6),
        "cpu_utilization_percent": round(100 * cpu_seconds / elapsed, 2),
        "peak_process_rss_mb": round(rss_mb, 2),
        "gpu_memory_mb": None,
        "gpu_profile": "not_run",
        "elapsed_seconds": round(elapsed, 3),
        "acceptance_targets": {
            "p95_latency_ms_below": 500,
            "updates_per_second_per_stream_at_least": 15,
        },
        "passed": p95_ms < 500 and updates_per_stream_second >= 15,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frames", type=int, default=600)
    parser.add_argument("--streams", type=int, default=1)
    parser.add_argument("--tracks", type=int, default=4)
    parser.add_argument("--drop-every", type=int, default=0)
    args = parser.parse_args()
    if args.frames < 2 or args.streams < 1 or args.tracks < 1 or args.drop_every < 0:
        parser.error("frames >= 2, streams >= 1, tracks >= 1 and drop-every >= 0 are required")
    result = run(args.frames, args.streams, args.tracks, args.drop_every)
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
