import json
import sys
import types
import uuid

from scenelock import OpenAICompatibleFrameAnalyzer, build_observed_state


class FakeVisionAnalyzer(OpenAICompatibleFrameAnalyzer):
    def __init__(self, result):
        super().__init__("vision-test-key", base_url="https://vision.example/v1", model="vision-test")
        self.result = result
        self.last_payload = None

    def _request(self, payload):
        self.last_payload = payload
        return {"choices":[{"message":{"content":json.dumps(self.result)}}]}


def test_model_backed_analyzer_sends_explicit_intent_and_normalizes_observations(monkeypatch):
    fake_cv2 = types.SimpleNamespace(
        IMWRITE_JPEG_QUALITY=1,
        imencode=lambda *args: (True, types.SimpleNamespace(tobytes=lambda: b"jpeg-bytes")),
    )
    monkeypatch.setitem(sys.modules, "cv2", fake_cv2)
    entity_id = str(uuid.uuid4())
    analyzer = FakeVisionAnalyzer({
        "entities":[{
            "entity_id":entity_id,"present":True,"confidence":0.93,
            "observed_facial_expression":"smiling","identity_match":True,
            "appearance_match":True,"blocking_match":True,
            "evidence_description":"The character's mouth corners are raised in a visible smile."
        }],
        "unregistered_entities":[],
    })
    shot = {
        "id":str(uuid.uuid4()),"entity_ids":[entity_id],
        "intent":{"entity_performance":[{"entity_id":entity_id,"emotional_intent":"angry"}]},
    }
    result = analyzer.analyze(object(), 1.5, shot)
    assert result["entities"][0]["attributes"]["observed_facial_expression"] == "smiling"
    assert result["entities"][0]["confidence"] == 0.93
    system = analyzer.last_payload["messages"][0]["content"]
    assert "Do not infer emotion" in system
    user_context = analyzer.last_payload["messages"][1]["content"][0]["text"]
    assert '"emotional_intent": "angry"' in user_context


def test_observed_state_builder_flags_angry_smile_and_preserves_frame_evidence():
    entity_id, shot_id, asset_id = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    shot = {
        "id":shot_id,"entity_ids":[entity_id],
        "intent":{"entity_performance":[{"entity_id":entity_id,"emotional_intent":"angry"}]},
    }
    asset = {"id":asset_id,"kind":"video","uri":"scenelock://assets/test.mp4"}
    result = build_observed_state(shot, asset, [{
        "timestamp_seconds":2.25,
        "entities":[{
            "entity_id":entity_id,"present":True,"confidence":0.91,
            "attributes":{"observed_facial_expression":"smiling","blocking_match":True},
            "evidence_description":"Visible smile during the directed angry performance.",
        }],
        "unregistered_entities":[{
            "track_id":"background-person-1","confidence":0.84,
            "screen_position":"far_left","evidence_description":"A background person is visible at far left.",
        }],
    }], "vision-test-1")
    observed = result["observed_state"]
    known = next(item for item in observed["entity_observations"] if item["entity_id"] == entity_id)
    unknown = next(item for item in observed["entity_observations"] if item["entity_id"] != entity_id)
    assert known["attributes"]["performance_consistency_match"] is False
    assert known["attributes"]["expression_samples"][0]["timestamp_seconds"] == 2.25
    assert unknown["attributes"]["unregistered_track_id"] == "background-person-1"
    assert result["evidence"][0]["asset_id"] == asset_id
    assert result["evidence"][0]["frame_timestamp_seconds"] == 2.25


def test_model_analyzer_requires_credentials():
    import pytest
    with pytest.raises(ValueError, match="SCENELOCK_VISION_API_KEY"):
        OpenAICompatibleFrameAnalyzer(None)


def test_frame_aggregation_catches_one_frame_forbidden_expression_even_if_not_majority():
    entity_id, shot_id, asset_id = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    shot = {
        "id":shot_id,"entity_ids":[entity_id],
        "intent":{"entity_performance":[{
            "entity_id":entity_id,"emotional_intent":"calm",
            "forbidden_expressions":["smiling"],
        }]},
    }
    asset = {"id":asset_id,"kind":"video","uri":"scenelock://assets/test.mp4"}
    frames = []
    for timestamp, expression in [(0.0,"neutral"),(0.5,"neutral"),(1.0,"smiling"),(1.5,"neutral")]:
        frames.append({
            "timestamp_seconds":timestamp,
            "entities":[{
                "entity_id":entity_id,"present":True,"confidence":0.9,
                "attributes":{"observed_facial_expression":expression},
                "evidence_description":"Frame observation.",
            }],
            "unregistered_entities":[],
        })
    result = build_observed_state(shot,asset,frames,"vision-test-1")
    observed = result["observed_state"]["entity_observations"][0]
    assert observed["attributes"]["observed_facial_expression"] == "neutral"
    assert observed["attributes"]["performance_consistency_match"] is False


def test_analyzer_rejects_blank_explicit_key_and_unsafe_endpoint():
    import pytest
    with pytest.raises(ValueError, match="SCENELOCK_VISION_API_KEY"):
        OpenAICompatibleFrameAnalyzer("")
    with pytest.raises(ValueError, match="HTTPS API URL"):
        OpenAICompatibleFrameAnalyzer("key", base_url="http://vision.example/v1")
    with pytest.raises(ValueError, match="HTTPS API URL"):
        OpenAICompatibleFrameAnalyzer("key", base_url="https://user:pass@vision.example/v1")


def test_analyzer_sanitizes_untrusted_model_fields_and_unknown_labels(monkeypatch):
    fake_cv2 = types.SimpleNamespace(IMWRITE_JPEG_QUALITY=1, imencode=lambda *args: (True, types.SimpleNamespace(tobytes=lambda: b"jpeg-bytes")))
    monkeypatch.setitem(sys.modules, "cv2", fake_cv2)
    entity_id = str(uuid.uuid4())
    analyzer = FakeVisionAnalyzer({
        "entities": [{"entity_id": entity_id, "present": "yes", "confidence": 1.7, "observed_facial_expression": "secretly plotting", "identity_match": "yes", "screen_position": "teleporting", "evidence_description": "x" * 800},
                     {"entity_id": entity_id, "present": True, "confidence": 0.99, "observed_facial_expression": "smiling"}],
        "unregistered_entities": [{"track_id": "background-1", "confidence": float("nan"), "screen_position": "somewhere", "evidence_description": "y" * 900}],
    })
    result = analyzer.analyze(object(), 1.0, {"id": "shot-1", "entity_ids": [entity_id]})
    observed = result["entities"][0]
    assert len(result["entities"]) == 1
    assert observed["present"] is None
    assert observed["confidence"] == 0.0
    assert observed["attributes"]["observed_facial_expression"] is None
    assert observed["attributes"]["identity_match"] is None
    assert observed["attributes"]["screen_position"] is None
    assert len(observed["evidence_description"]) == 500
    assert result["unregistered_entities"][0]["confidence"] == 0.0
    assert result["unregistered_entities"][0]["screen_position"] is None
    assert len(result["unregistered_entities"][0]["evidence_description"]) == 500


def test_performance_conflict_requires_reliable_visual_evidence():
    entity_id, shot_id, asset_id = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    shot = {"id": shot_id, "entity_ids": [entity_id], "intent": {"entity_performance": [{"entity_id": entity_id, "emotional_intent": "angry"}]}}
    asset = {"id": asset_id, "kind": "video", "uri": "scenelock://assets/test.mp4"}
    low = build_observed_state(shot, asset, [{"timestamp_seconds": 1.0, "entities": [{"entity_id": entity_id, "present": True, "confidence": 0.4, "attributes": {"observed_facial_expression": "smiling"}}], "unregistered_entities": []}], "vision-test-1.1")
    assert low["observed_state"]["entity_observations"][0]["attributes"]["performance_consistency_match"] is None
    high = build_observed_state(shot, asset, [{"timestamp_seconds": 1.0, "entities": [{"entity_id": entity_id, "present": True, "confidence": 0.9, "attributes": {"observed_facial_expression": "smiling"}}], "unregistered_entities": []}], "vision-test-1.1")
    assert high["observed_state"]["entity_observations"][0]["attributes"]["performance_consistency_match"] is False


def test_expression_tie_break_is_deterministic():
    entity_id, shot_id, asset_id = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    shot = {"id": shot_id, "entity_ids": [entity_id], "intent": {}}
    asset = {"id": asset_id, "kind": "video", "uri": "scenelock://assets/test.mp4"}
    frames = [{"timestamp_seconds": t, "entities": [{"entity_id": entity_id, "present": True, "confidence": 0.9, "attributes": {"observed_facial_expression": expression}}], "unregistered_entities": []} for t, expression in [(0.0, "frowning"), (1.0, "smiling")]]
    result = build_observed_state(shot, asset, frames, "vision-test-1.1")
    assert result["observed_state"]["entity_observations"][0]["attributes"]["observed_facial_expression"] == "frowning"

def test_analyzer_discards_malformed_untrusted_entity_ids_and_positions(monkeypatch):
    fake_cv2 = types.SimpleNamespace(IMWRITE_JPEG_QUALITY=1, imencode=lambda *args: (True, types.SimpleNamespace(tobytes=lambda: b"jpeg-bytes")))
    monkeypatch.setitem(sys.modules, "cv2", fake_cv2)
    entity_id = str(uuid.uuid4())
    analyzer = FakeVisionAnalyzer({
        "entities": [{"entity_id": ["not", "hashable"], "present": True}],
        "unregistered_entities": [{"track_id": "extra-1", "confidence": 0.9, "screen_position": ["invalid"]}],
    })
    result = analyzer.analyze(object(), 0.0, {"id": "shot-1", "entity_ids": [entity_id]})
    assert result["entities"] == []
    assert result["unregistered_entities"][0]["screen_position"] is None