# Live continuity and multimodal tracking

The SDK includes a local-first foundation for continuous audio/video processing and multimodal tracking. It is designed to integrate into an application that owns its cameras, transport, models and operational controls.

## Live ingest boundary

The streaming package provides asynchronous stream interfaces, typed packets, presentation timestamps, bounded jitter buffering, audio/video packet association, reconnect supervision and a bounded frame router.

RTSP, WebRTC and SRT are represented by protocol types. The host application supplies a transport source and manages camera credentials. An optional GStreamer bridge can connect an installed GStreamer pipeline to the SDK. WebRTC signaling and ICE negotiation remain host-application responsibilities.

The SDK does not automatically open cameras, run a signaling server or upload footage to SceneLock Cloud.

## Tracking and identity

The tracking pipeline supports person detections, track lifecycle, motion-aware association and cross-shot identity matching. The identity gallery supports configurable retention/decay and optional local SQLite persistence.

A similarity match is a candidate, not a calibrated probability. New or ambiguous matches must not be automatically confirmed as a known person. Applications should provide a human confirmation path and protect any stored descriptors as sensitive data.

## Gaze and active speaker

Calibrated gaze outputs depend on camera calibration and the selected estimator. Active-speaker alignment uses audio/video observations and timestamps. These outputs are evidence with uncertainty, not proof of attention, identity, emotion or intent.

Do not infer emotion from pixels. Filmmaker instructions remain canonical. When observation conflicts with approved direction, report the discrepancy for review.

## Model and hardware requirements

The base SDK does not silently download model weights. Install optional Python extras and provision compatible model files yourself. Pin model versions and checksums in your deployment process.

Synthetic CPU benchmarks are useful for regression testing but do not certify NVIDIA GPU throughput or production camera performance. Run workstation tests with the actual camera, model, resolution, stream count and target hardware.

## Operational measurements

Monitor at least:

- Frame pipeline P50/P95/P99 latency.
- Updates per second per stream.
- Dropped frames and queue pressure.
- Audio/video offset.
- Reconnect and recovery duration.
- Track switches and identity confirmation events.
- CPU, GPU and memory use.

See [M6.5-H7 production acceptance](development/m6.5-h7-production-acceptance.md) for the benchmark profiles and release targets.
