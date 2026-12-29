"""Local-first audio and audiovisual speaker-alignment primitives."""
from .active_speaker import (
    ActiveSpeakerScorer,
    AudioVisualSpeakerAligner,
    FaceTrackSample,
    SpeakerAlignment,
    TalkNetAdapter,
)
from .audio_buffer import (
    AudioBuffer,
    AudioBufferStats,
    AudioVideoSyncMonitor,
    SyncDrift,
)
from .diarization import DiarizedSegment, SessionDiarizer
from .embeddings import SpeakerEmbedding, SpeakerEmbeddingEncoder, WavLMAdapter
from .ingest import AudioChunk, AudioPacketIngestor
from .transcript_alignment import (
    TranscriptSpeechMatch,
    TranscriptWord,
    align_transcript,
)
from .vad import SileroVADAdapter, SpeechInterval, VoiceActivityDetector

__all__ = [
    "ActiveSpeakerScorer", "AudioBuffer", "AudioBufferStats", "AudioChunk",
    "AudioPacketIngestor", "AudioVideoSyncMonitor", "AudioVisualSpeakerAligner",
    "DiarizedSegment", "FaceTrackSample", "SessionDiarizer", "SileroVADAdapter",
    "SpeakerAlignment", "SpeakerEmbedding", "SpeakerEmbeddingEncoder",
    "SpeechInterval", "SyncDrift", "TalkNetAdapter", "TranscriptSpeechMatch",
    "TranscriptWord", "VoiceActivityDetector", "WavLMAdapter", "align_transcript",
]
