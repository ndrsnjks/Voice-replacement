"""
Text‑to‑speech helpers using ElevenLabs to generate audio segments for a list
of sentences. Returns a list of pydub AudioSegment objects.  Chunks that fail
to generate are returned as None so that the caller can handle them.
"""

import os
from io import BytesIO
from typing import List, Optional

from pydub import AudioSegment

# Try to import ElevenLabs; if not installed or API key is not set, we fall
# back to OpenAI TTS.  This logic allows the worker to run even if one
# provider is missing.
try:
    from elevenlabs.client import ElevenLabs
    from elevenlabs import VoiceSettings
except Exception:
    ElevenLabs = None
    VoiceSettings = None

def tts(sentences: List[str], options: dict) -> List[Optional[AudioSegment]]:
    """
    Generate audio for each sentence using ElevenLabs.

    :param sentences: List of sentences to synthesise
    :param options: Dict of options such as voice_id, speed, model_id
    :return: List of AudioSegment or None if generation failed
    """
    return _tts_eleven(sentences, options)


def _tts_eleven(sentences: List[str], options: dict) -> List[Optional[AudioSegment]]:
    if not ElevenLabs or not os.environ.get('ELEVENLABS_API_KEY'):
        print("ElevenLabs requested but not configured; returning None chunks.")
        return [None for _ in sentences]
    eleven = ElevenLabs(api_key=os.environ['ELEVENLABS_API_KEY'])
    voice_id = options.get('voice_id') or os.environ.get('ELEVENLABS_VOICE_ID')
    if not voice_id:
        return [None for _ in sentences]
    model_id = options.get('model_id', 'eleven_multilingual_v2')
    speed = float(options.get('speed', 0.85))
    settings = VoiceSettings(speed=speed)
    results: List[Optional[AudioSegment]] = []
    for text in sentences:
        try:
            data = b"".join(eleven.text_to_speech.convert(
                voice_id=voice_id, text=text, model_id=model_id,
                output_format='mp3_44100_128', voice_settings=settings
            ))
            results.append(AudioSegment.from_mp3(BytesIO(data)))
        except Exception as e:
            print(f"ElevenLabs TTS failed: {e}")
            results.append(None)
    return results