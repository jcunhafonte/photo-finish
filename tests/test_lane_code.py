import photo_finish
import web


class _Block:
    def __init__(self, path, replacement):
        self.path = path
        self.replacement = replacement


def _collector():
    calls = []

    def emit_code(text, now, final, hypothesis):
        calls.append(
            {"text": text, "now": now, "final": final, "hypothesis": hypothesis}
        )

    return calls, emit_code


def test_code_stream_throttle():
    calls, emit = _collector()
    stream = photo_finish._CodeStream({"pkg/mod.py"}, emit)
    stream.feed("FILE: pkg/mod.py\n<<<<<<< SEARCH\n", 0.0)
    assert calls == []
    stream.feed("x = 1\n", 0.05)
    assert calls == []
    stream.feed("y = 2\n", 0.2)
    assert len(calls) == 1
    assert calls[0]["now"] == 0.2
    assert calls[0]["final"] is False
    assert calls[0]["hypothesis"] is None
    assert "x = 1" in calls[0]["text"]
    assert "y = 2" in calls[0]["text"]


def test_code_stream_cap():
    calls, emit = _collector()
    stream = photo_finish._CodeStream({"pkg/mod.py"}, emit)
    stream.feed("FILE: pkg/mod.py\n<<<<<<< SEARCH\n", 0.0)
    stream.feed("a" * 5000, 0.2)
    assert len(calls) == 1
    assert len(calls[0]["text"]) == photo_finish.CODE_SNIPPET_MAX


def test_code_stream_ignores_disallowed_file():
    calls, emit = _collector()
    stream = photo_finish._CodeStream({"pkg/mod.py"}, emit)
    stream.feed("FILE: other.py\n<<<<<<< SEARCH\n", 0.0)
    stream.feed("x = 1\n", 0.2)
    assert calls == []
    assert stream.started is False


def test_code_stream_final_hypothesis():
    calls, emit = _collector()
    stream = photo_finish._CodeStream({"pkg/mod.py"}, emit)
    stream.feed("FILE: pkg/mod.py\n<<<<<<< SEARCH\n", 0.0)
    stream.feed("x = 1\n", 0.2)
    assert len(calls) == 1
    stream.finish(0.3, "Update mod.py")
    assert len(calls) == 2
    assert calls[1]["final"] is True
    assert calls[1]["hypothesis"] == "Update mod.py"
    assert calls[1]["now"] == 0.3


def test_code_stream_first_block_only():
    calls, emit = _collector()
    stream = photo_finish._CodeStream({"pkg/mod.py"}, emit)
    chunk = (
        "FILE: pkg/mod.py\n"
        "<<<<<<< SEARCH\n"
        "x = 1\n"
        "=======\n"
        "y = 2\n"
        ">>>>>>> REPLACE\n"
        "FILE: forbidden.py\n"
        "<<<<<<< SEARCH\n"
        "z = 3\n"
        "=======\n"
        "w = 4\n"
        ">>>>>>> REPLACE\n"
        "trailing prose\n"
    )
    stream.feed(chunk, 0.2)
    assert len(calls) == 1
    text = calls[0]["text"]
    assert "x = 1" in text
    assert "y = 2" in text
    assert ">>>>>>> REPLACE" in text
    assert "forbidden.py" not in text
    assert "z = 3" not in text
    assert "trailing prose" not in text


def test_hypothesis_deterministic():
    assert (
        photo_finish._hypothesis(
            [_Block("pkg/mod.py", ["x = 1"])], {"pkg/mod.py"}
        )
        == "Update mod.py"
    )
    assert (
        photo_finish._hypothesis(
            [_Block("pkg/mod.py", ["if i < 0: raise IndexError"])],
            {"pkg/mod.py"},
        )
        == "Guard negative index"
    )
    assert (
        photo_finish._hypothesis(
            [_Block("other.py", ["x = 1"])], {"pkg/mod.py"}
        )
        == "Update source"
    )


def test_sanitize_lane_code_strips_controls_preserves_newline():
    event = {
        "type": "lane_code",
        "index": 0,
        "round": 1,
        "text": "a\x00b\x07c\nd\te\u202ef",
    }
    out = web.sanitize_event(event, "race")
    assert out is not None
    assert out["type"] == "lane_code"
    assert out["mode"] == "race"
    assert out["round"] == 1
    assert out["index"] == 0
    assert out["text"] == "abc\nd\tef"


def test_sanitize_lane_code_rejects_auto_mode():
    event = {"type": "lane_code", "index": 0, "round": 1, "text": "x"}
    assert web.sanitize_event(event, "auto") is None


def test_sanitize_lane_code_validates_index_and_round():
    base = {"type": "lane_code", "text": "x"}
    assert web.sanitize_event({**base, "index": 8, "round": 1}, "race") is None
    assert web.sanitize_event({**base, "index": -1, "round": 1}, "race") is None
    assert web.sanitize_event({**base, "index": 0, "round": 0}, "race") is None
    assert web.sanitize_event({**base, "index": 0, "round": 4}, "race") is None
    assert web.sanitize_event({**base, "index": True, "round": 1}, "race") is None
    assert web.sanitize_event({**base, "index": 0, "round": 1}, "race") is not None


def test_sanitize_lane_code_empty_after_strip():
    event = {"type": "lane_code", "index": 0, "round": 1, "text": "\x00\x01"}
    assert web.sanitize_event(event, "race") is None


def test_repro_excerpt_known_index_error():
    excerpt = "Failed: DID NOT RAISE <class 'IndexError'>"
    line = "E       " + excerpt
    assert photo_finish._repro_excerpt(line) == excerpt


def test_repro_excerpt_rejects_arbitrary_and_altered():
    assert photo_finish._repro_excerpt("collected 1 item\n1 passed") is None
    assert (
        photo_finish._repro_excerpt(
            "E       Failed: DID NOT RAISE <class 'ValueError'>"
        )
        is None
    )


def test_sanitize_ready_excerpt():
    excerpt = "Failed: DID NOT RAISE <class 'IndexError'>"
    event = {"type": "stage", "stage": "ready", "excerpt": excerpt}
    out = web.sanitize_event(event, "race", stream_code=True)
    assert out is not None
    assert out["excerpt"] == excerpt
    out = web.sanitize_event(event, "race", stream_code=False)
    assert out is not None
    assert "excerpt" not in out
    out = web.sanitize_event(event, "auto", stream_code=True)
    assert out is not None
    assert "excerpt" not in out
    bad = {"type": "stage", "stage": "ready", "excerpt": "arbitrary"}
    out = web.sanitize_event(bad, "race", stream_code=True)
    assert out is not None
    assert "excerpt" not in out
