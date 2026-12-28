import math

from worker_python_audio_stub import make_silent_then_tone

from audio_analysis import find_speech_start
from video import build_timeline_exact


def test_find_speech_start_detects_offset(tmp_path, monkeypatch):
    # Build a synthetic mp3: 2.0s silence then 1.0s tone
    p = tmp_path / "synthetic.mp3"
    make_silent_then_tone(str(p), pre_silence_ms=2000, tone_ms=1000)
    off = find_speech_start(str(p))
    assert 1.6 <= off <= 2.2, f"expected ~2.0s, got {off}"


def test_build_timeline_exact_respects_start_ms():
    # One chunk mapped to sentence starting at 2s
    sentences = [{ 'idx': 1, 'start': 2.0, 'end': 5.0, 'text': 'Hello world.' }]
    # Fake audio chunk of 1000ms
    class _Seg:
        def __len__(self):
            return 1000
    audio_chunks = [_Seg()]
    mapping = [{ 'chunk': 1, 'sentence_idx': 1 }]
    tl = build_timeline_exact(mapping, sentences, audio_chunks, video_duration_sec=10.0)
    assert len(tl) == 1
    assert 1990 <= tl[0]['start'] <= 2010

