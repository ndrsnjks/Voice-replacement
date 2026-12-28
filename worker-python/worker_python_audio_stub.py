from pydub import AudioSegment
from pydub.generators import Sine


def make_silent_then_tone(path: str, pre_silence_ms: int = 2000, tone_ms: int = 1000, freq_hz: int = 440):
    silent = AudioSegment.silent(duration=pre_silence_ms)
    tone = Sine(freq_hz).to_audio_segment(duration=tone_ms)
    out = silent + tone
    out.export(path, format='mp3', bitrate='128k')


