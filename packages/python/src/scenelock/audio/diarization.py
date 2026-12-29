"""Within-session speaker clustering; no persistent voice identity or voiceprints."""
from __future__ import annotations

import math
from dataclasses import dataclass

from .embeddings import SpeakerEmbedding


@dataclass(frozen=True, slots=True)
class DiarizedSegment:
    segment_id: str
    speaker_id: str
    start_pts_ns: int
    end_pts_ns: int
    similarity: float


def _cosine(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    if len(a) != len(b):
        raise ValueError("speaker embedding dimensions do not match")
    norm_a = math.sqrt(sum(value * value for value in a))
    norm_b = math.sqrt(sum(value * value for value in b))
    if norm_a == 0 or norm_b == 0:
        raise ValueError("speaker embeddings must have non-zero norm")
    return sum(x * y for x, y in zip(a, b)) / (norm_a * norm_b)


class SessionDiarizer:
    """Assign temporary speaker labels within one session only.

    Embeddings are held in memory and cleared by reset(). Labels are not
    biometric identities and must never be reused across projects or sessions.
    """

    def __init__(self, *, similarity_threshold: float = 0.78) -> None:
        if not -1 <= similarity_threshold <= 1:
            raise ValueError("similarity_threshold must be between -1 and 1")
        self.similarity_threshold = similarity_threshold
        self._centroids: dict[str, tuple[float, ...]] = {}
        self._counts: dict[str, int] = {}
        self._next_id = 1

    def assign(self, embedding: SpeakerEmbedding) -> DiarizedSegment:
        best_id, best_score = None, -1.0
        for speaker_id, centroid in self._centroids.items():
            score = _cosine(embedding.vector, centroid)
            if score > best_score:
                best_id, best_score = speaker_id, score
        if best_id is None or best_score < self.similarity_threshold:
            best_id = f"speaker-{self._next_id}"
            self._next_id += 1
            self._centroids[best_id] = embedding.vector
            self._counts[best_id] = 1
            best_score = 1.0
        else:
            count = self._counts[best_id]
            old = self._centroids[best_id]
            updated = tuple((old[i] * count + embedding.vector[i]) / (count + 1)
                            for i in range(len(old)))
            self._centroids[best_id] = updated
            self._counts[best_id] = count + 1
        return DiarizedSegment(embedding.segment_id, best_id,
                               embedding.start_pts_ns, embedding.end_pts_ns, best_score)

    def reset(self) -> None:
        self._centroids.clear()
        self._counts.clear()
        self._next_id = 1
