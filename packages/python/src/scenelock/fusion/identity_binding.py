"""Local appearance-gallery matching with explicit human confirmation.

Embeddings are caller-produced (for example, local OSNet/CLIP descriptors).
The gallery never loads a model, downloads weights, or performs hosted inference.
Candidate similarity is evidence only; a binding becomes confirmed only after
an explicit application/user approval.
"""
from __future__ import annotations

import json
import math
import sqlite3
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any
from uuid import UUID


class IdentityStatus(str, Enum):
    CONFIRMED = "confirmed"
    CANDIDATE = "candidate"
    UNKNOWN = "unknown"
    AMBIGUOUS = "ambiguous"


@dataclass(frozen=True, slots=True)
class IdentityMatch:
    stream_id: str
    track_id: str
    pts_ns: int
    status: IdentityStatus
    confidence: float
    global_person_id: str | None = None
    candidate_global_person_id: str | None = None
    entity_id: str | None = None
    candidate_entity_id: str | None = None
    second_best_confidence: float | None = None
    reason: str | None = None

    def __post_init__(self) -> None:
        if not self.stream_id.strip() or not self.track_id.strip():
            raise ValueError("stream_id and track_id are required")
        if isinstance(self.pts_ns, bool) or not isinstance(self.pts_ns, int) or self.pts_ns < 0:
            raise ValueError("pts_ns must be a non-negative integer")
        _unit(self.confidence, "confidence")
        if self.entity_id is not None:
            UUID(self.entity_id)
        if self.candidate_entity_id is not None:
            UUID(self.candidate_entity_id)
        if self.second_best_confidence is not None:
            _unit(self.second_best_confidence, "second_best_confidence")
        if self.status == IdentityStatus.CONFIRMED:
            if not self.global_person_id or self.candidate_global_person_id is not None:
                raise ValueError("confirmed identity requires global_person_id only")
            if self.candidate_entity_id is not None:
                raise ValueError("confirmed identity cannot expose candidate_entity_id")
        elif self.global_person_id is not None or self.entity_id is not None:
            raise ValueError("unconfirmed identity must not expose global_person_id or entity_id")
        if self.status == IdentityStatus.CANDIDATE and not self.candidate_global_person_id:
            raise ValueError("candidate identity requires candidate_global_person_id")
        if self.status != IdentityStatus.CANDIDATE and (
            self.candidate_global_person_id is not None or self.candidate_entity_id is not None
        ):
            raise ValueError("only candidate matches may expose candidate identity fields")

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "confidence": self.confidence,
            "global_person_id": self.global_person_id,
            "candidate_global_person_id": self.candidate_global_person_id,
            "entity_id": self.entity_id,
            "candidate_entity_id": self.candidate_entity_id,
            "second_best_confidence": self.second_best_confidence,
            "reason": self.reason,
        }


def _unit(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    if not 0 <= value <= 1:
        raise ValueError(f"{name} must be between 0 and 1")
    return float(value)


def _embedding(values: Sequence[float]) -> tuple[float, ...]:
    if isinstance(values, (str, bytes)) or len(values) == 0:
        raise ValueError("embedding must be a non-empty numeric sequence")
    if any(isinstance(value, bool) for value in values):
        raise ValueError("embedding values must be numeric, not boolean")
    result = tuple(float(value) for value in values)
    if not all(math.isfinite(value) for value in result):
        raise ValueError("embedding values must be finite")
    if math.sqrt(sum(value * value for value in result)) <= 1e-12:
        raise ValueError("embedding must have non-zero norm")
    return result


def _cosine(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    if len(left) != len(right):
        raise ValueError("embedding dimensions do not match")
    denominator = math.sqrt(sum(x * x for x in left) * sum(y * y for y in right))
    if denominator <= 1e-12:
        raise ValueError("embedding must have non-zero norm")
    return max(-1.0, min(1.0, sum(x * y for x, y in zip(left, right)) / denominator))


class IdentityGallery:
    """TTL-bounded local identity gallery with opt-in SQLite persistence.

    A new similarity match is always a candidate until confirm() is called. Only explicitly
    enrolled/confirmed descriptors enter the gallery, preventing candidate
    feedback from silently poisoning future matches. PTS orders observations
    within a stream; wall-clock time is used for cross-stream TTL expiry and
    configurable exponential confidence decay.
    """

    def __init__(
        self,
        storage_path: str | Path | None = None,
        *,
        ttl_seconds: float = 86_400.0,
        match_threshold: float = 0.82,
        ambiguity_margin: float = 0.04,
        decay_half_life_seconds: float = 3_600.0,
        clock_ns: Callable[[], int] = time.time_ns,
    ) -> None:
        if isinstance(ttl_seconds, bool) or not math.isfinite(ttl_seconds) or ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        _unit(match_threshold, "match_threshold")
        if isinstance(ambiguity_margin, bool) or not math.isfinite(ambiguity_margin) or not 0 <= ambiguity_margin <= 1:
            raise ValueError("ambiguity_margin must be between 0 and 1")
        if isinstance(decay_half_life_seconds, bool) or not math.isfinite(decay_half_life_seconds) or decay_half_life_seconds <= 0:
            raise ValueError("decay_half_life_seconds must be positive")
        self.ttl_ns = int(ttl_seconds * 1_000_000_000)
        self.match_threshold = float(match_threshold)
        self.ambiguity_margin = float(ambiguity_margin)
        self.decay_half_life_ns = int(decay_half_life_seconds * 1_000_000_000)
        self._clock_ns = clock_ns
        if storage_path is not None:
            Path(storage_path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(storage_path) if storage_path is not None else ":memory:")
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("""
            CREATE TABLE IF NOT EXISTS identity_embeddings (
                global_person_id TEXT NOT NULL,
                entity_id TEXT,
                vector_json TEXT NOT NULL,
                approved_by TEXT NOT NULL,
                updated_at_ns INTEGER NOT NULL
            )
        """)
        embedding_columns = {
            row[1] for row in self._db.execute("PRAGMA table_info(identity_embeddings)")
        }
        if "approved_by" not in embedding_columns:
            self._db.execute(
                "ALTER TABLE identity_embeddings ADD COLUMN approved_by TEXT NOT NULL DEFAULT ''"
            )
        self._db.execute("""
            CREATE TABLE IF NOT EXISTS track_bindings (
                stream_id TEXT NOT NULL,
                track_id TEXT NOT NULL,
                global_person_id TEXT NOT NULL,
                entity_id TEXT,
                approved_by TEXT NOT NULL,
                updated_at_ns INTEGER NOT NULL,
                PRIMARY KEY (stream_id, track_id)
            )
        """)
        self._db.commit()

    def _prune(self, now: int) -> None:
        cutoff = now - self.ttl_ns
        self._db.execute("DELETE FROM identity_embeddings WHERE updated_at_ns < ?", (cutoff,))
        self._db.execute("DELETE FROM track_bindings WHERE updated_at_ns < ?", (cutoff,))
        self._db.commit()

    def enroll(
        self,
        global_person_id: str,
        embedding: Sequence[float],
        *,
        approved_by: str,
        entity_id: str | None = None,
    ) -> None:
        """Add an explicitly approved reference descriptor to the gallery."""
        if not isinstance(global_person_id, str) or not global_person_id.strip():
            raise ValueError("global_person_id is required")
        if not isinstance(approved_by, str) or not approved_by.strip():
            raise ValueError("approved_by is required")
        if entity_id is not None:
            UUID(entity_id)
        vector = _embedding(embedding)
        now = self._clock_ns()
        self._prune(now)
        self._db.execute(
            "INSERT INTO identity_embeddings (global_person_id, entity_id, vector_json, approved_by, updated_at_ns) VALUES (?, ?, ?, ?, ?)",
            (global_person_id, entity_id, json.dumps(vector), approved_by.strip(), now),
        )
        self._db.commit()

    def match(
        self,
        stream_id: str,
        track_id: str,
        pts_ns: int,
        embedding: Sequence[float],
    ) -> IdentityMatch:
        """Return confirmed, candidate, unknown or ambiguous identity evidence."""
        if (not isinstance(stream_id, str) or not stream_id.strip()
                or not isinstance(track_id, str) or not track_id.strip()):
            raise ValueError("stream_id and track_id are required")
        if isinstance(pts_ns, bool) or not isinstance(pts_ns, int) or pts_ns < 0:
            raise ValueError("pts_ns must be a non-negative integer")
        vector = _embedding(embedding)
        now = self._clock_ns()
        self._prune(now)
        binding = self._db.execute(
            "SELECT global_person_id, entity_id FROM track_bindings WHERE stream_id=? AND track_id=?",
            (stream_id, track_id),
        ).fetchone()
        if binding:
            self._db.execute(
                "UPDATE track_bindings SET updated_at_ns=? WHERE stream_id=? AND track_id=?",
                (now, stream_id, track_id),
            )
            self._db.commit()
            return IdentityMatch(stream_id, track_id, pts_ns, IdentityStatus.CONFIRMED,
                                 1.0, global_person_id=binding[0], entity_id=binding[1],
                                 reason="explicitly_confirmed_binding")

        rows = self._db.execute(
            "SELECT global_person_id, entity_id, vector_json, updated_at_ns FROM identity_embeddings"
        ).fetchall()
        best_by_identity: dict[str, tuple[float, str | None]] = {}
        for global_id, entity_id, vector_json, updated_at_ns in rows:
            stored = tuple(json.loads(vector_json))
            if len(stored) != len(vector):
                continue
            raw_score = max(0.0, _cosine(vector, stored))
            age_ns = max(0, now - updated_at_ns)
            decay = math.exp(-math.log(2) * age_ns / self.decay_half_life_ns)
            score = raw_score * decay
            previous = best_by_identity.get(global_id)
            if previous is None or score > previous[0]:
                best_by_identity[global_id] = (score, entity_id)
        ranked = sorted(
            ((score, global_id, entity_id) for global_id, (score, entity_id) in best_by_identity.items()),
            key=lambda item: (-item[0], item[1]),
        )
        if not ranked or ranked[0][0] < self.match_threshold:
            return IdentityMatch(stream_id, track_id, pts_ns, IdentityStatus.UNKNOWN,
                                 ranked[0][0] if ranked else 0.0,
                                 second_best_confidence=ranked[1][0] if len(ranked) > 1 else None,
                                 reason="no_gallery_match_above_threshold")
        best = ranked[0]
        second = ranked[1] if len(ranked) > 1 else None
        if second and best[0] - second[0] < self.ambiguity_margin:
            return IdentityMatch(stream_id, track_id, pts_ns, IdentityStatus.AMBIGUOUS,
                                 best[0], second_best_confidence=second[0],
                                 reason="top_identity_scores_are_too_close")
        return IdentityMatch(
            stream_id, track_id, pts_ns, IdentityStatus.CANDIDATE, best[0],
            candidate_global_person_id=best[1], candidate_entity_id=best[2],
            second_best_confidence=second[0] if second else None,
            reason="human_confirmation_required",
        )

    def confirm(
        self,
        match: IdentityMatch,
        *,
        approved_by: str,
        embedding: Sequence[float] | None = None,
    ) -> IdentityMatch:
        """Persist a track-to-global-person binding after explicit approval."""
        if match.status != IdentityStatus.CANDIDATE or not match.candidate_global_person_id:
            raise ValueError("only a candidate match can be confirmed")
        if not isinstance(approved_by, str) or not approved_by.strip():
            raise ValueError("approved_by is required")
        now = self._clock_ns()
        self._prune(now)
        global_id = match.candidate_global_person_id
        available = self._db.execute(
            "SELECT 1 FROM identity_embeddings WHERE global_person_id=? LIMIT 1", (global_id,)
        ).fetchone()
        if available is None:
            raise ValueError("candidate gallery identity expired or was removed; run matching again")
        self._db.execute(
            """INSERT INTO track_bindings VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(stream_id, track_id) DO UPDATE SET
               global_person_id=excluded.global_person_id,
               entity_id=excluded.entity_id,
               approved_by=excluded.approved_by,
               updated_at_ns=excluded.updated_at_ns""",
            (match.stream_id, match.track_id, global_id, match.candidate_entity_id,
             approved_by.strip(), now),
        )
        if embedding is not None:
            vector = _embedding(embedding)
            self._db.execute(
                "INSERT INTO identity_embeddings (global_person_id, entity_id, vector_json, approved_by, updated_at_ns) VALUES (?, ?, ?, ?, ?)",
                (global_id, match.candidate_entity_id, json.dumps(vector), approved_by.strip(), now),
            )
        self._db.commit()
        return IdentityMatch(match.stream_id, match.track_id, match.pts_ns,
                             IdentityStatus.CONFIRMED, match.confidence,
                             global_person_id=global_id, entity_id=match.candidate_entity_id,
                             second_best_confidence=match.second_best_confidence,
                             reason="explicitly_confirmed_by:" + approved_by.strip())

    def reset_stream(self, stream_id: str) -> None:
        """Drop stream-local track handles while retaining approved global gallery entries."""
        self._db.execute("DELETE FROM track_bindings WHERE stream_id=?", (stream_id,))
        self._db.commit()

    def forget_identity(self, global_person_id: str) -> None:
        """Delete a gallery identity and all track bindings to it."""
        self._db.execute("DELETE FROM identity_embeddings WHERE global_person_id=?", (global_person_id,))
        self._db.execute("DELETE FROM track_bindings WHERE global_person_id=?", (global_person_id,))
        self._db.commit()

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> IdentityGallery:  # noqa: PYI034
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()
