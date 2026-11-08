from scripts.verify_runtime_config import unchanged


def test_removed_and_changed_overrides_are_drift() -> None:
    image = ["PATH=/usr/bin", "DEFAULT=original"]
    live = image + ["ANSWER_MIN_RERANK_SCORE=0.8"]
    assert unchanged(live, image, {"ANSWER_MIN_RERANK_SCORE": "0.8"})
    assert not unchanged(live, image, {})
    assert not unchanged(live, image, {"ANSWER_MIN_RERANK_SCORE": "0"})
    assert not unchanged(live, image, {"ANSWER_MIN_RERANK_SCORE": None})
    assert unchanged(image, image, {})
    assert unchanged(["PATH=/usr/bin"], image, {"DEFAULT": None})
    assert unchanged(["PATH=/usr/bin", "DEFAULT=a=b"], image, {"DEFAULT": "a=b"})
