"""
Lightweight audio analysis helpers to detect the start of speech.
Uses pydub for chunking and numpy FFT/volume heuristics.
"""

from typing import Optional, Tuple, List

import numpy as np
from pydub import AudioSegment
from pydub.silence import detect_nonsilent
import os
import json


def _analyze_audio_chunk(audio_chunk: AudioSegment, sample_rate: int) -> Optional[Tuple[float, float]]:
    """
    Analyze an audio chunk and return (speech_band_power_ratio, rms_volume).
    Returns None for too-short/silent chunks.
    """
    # pydub length is in milliseconds
    if len(audio_chunk) < 100:
        return None

    try:
        samples = np.array(audio_chunk.get_array_of_samples())
    except Exception:
        return None

    if samples.size == 0:
        return None

    max_abs = float(np.max(np.abs(samples)))
    if max_abs == 0.0:
        return None

    audio_data = samples.astype(np.float32) / max_abs
    # FFT
    fft = np.fft.fft(audio_data)
    freqs = np.fft.fftfreq(len(audio_data), 1.0 / sample_rate)
    # Narrower voice band: 300Hz–3400Hz typical telephony/voice band
    mask = (freqs >= 300) & (freqs <= 3400)
    total_power = float(np.sum(np.abs(fft) ** 2))
    speech_power = float(np.sum(np.abs(fft[mask]) ** 2)) if total_power > 0 else 0.0
    ratio = (speech_power / total_power) if total_power > 0 else 0.0
    rms = float(np.sqrt(np.mean(audio_data ** 2)))
    return ratio, rms


def _is_speech_like(audio_chunk: AudioSegment, sample_rate: int) -> bool:
    result = _analyze_audio_chunk(audio_chunk, sample_rate)
    if result is None:
        return False
    speech_ratio, volume = result
    # With voice-band ratio, a lower threshold works. Keep a small volume floor.
    return (speech_ratio > 0.30) and (volume > 0.02)


def find_speech_start(audio_path: str) -> float:
    """
    Hybrid onset detection:
    1) Spectral VAD in 0.4s windows/0.1s steps across a bounded early window.
    2) If no onset, rising-volume + spectral guard sustained >=300ms.
    3) If still none, bounded detect_nonsilent fallback.

    Returns onset seconds or 0.0 if none.
    """
    audio = AudioSegment.from_mp3(audio_path)
    if len(audio) <= 0:
        return 0.0
    sample_rate = int(audio.frame_rate)
    window_ms = 400
    step_ms = 100

    # Dynamic baseline from first 600ms
    baseline_seg = audio[:600]
    try:
        baseline_dbfs = baseline_seg.dBFS
    except Exception:
        baseline_dbfs = audio.dBFS
    # Compute baseline volume (RMS in our normalized metric) using windows inside first 600ms
    baseline_vol_samples: List[float] = []
    b_off = 0
    while b_off < min(600, len(audio)):
        m = _analyze_audio_chunk(audio[b_off : b_off + window_ms], sample_rate)
        if m:
            baseline_vol_samples.append(m[1])
        b_off += step_ms
    baseline_vol = float(np.median(baseline_vol_samples)) if baseline_vol_samples else 0.05

    # Stage A: allow true speech-at-0 within 0–0.6s (stricter gate)
    early_start_ms = 0
    early_end_ms = min(len(audio), 600)
    sustain_needed_early = 300
    sustain_accum = 0
    candidate_start_ms: Optional[int] = None
    off = early_start_ms
    prev_vol: Optional[float] = None
    while off < early_end_ms:
        chunk = audio[off : off + window_ms]
        metrics = _analyze_audio_chunk(chunk, sample_rate)
        if metrics is None:
            sr, vol = 0.0, 0.0
        else:
            sr, vol = metrics
        # Stricter and baseline-relative: require voice band and a rising attack
        vol_ok = vol >= max(0.20, baseline_vol * 2.5)
        rise_ok = (prev_vol is not None) and ((vol - prev_vol) >= 0.02) and ((vol - baseline_vol) >= 0.05)
        if (sr >= 0.30) and vol_ok and rise_ok:
            if candidate_start_ms is None:
                candidate_start_ms = off
            sustain_accum += step_ms
            if sustain_accum >= sustain_needed_early:
                offset_sec = min(4.0, float(candidate_start_ms) / 1000.0)
                if os.environ.get('VAD_DEBUG') == '1':
                    try:
                        print(json.dumps({'vad_onset': {'stage': 'A', 'offset_sec': offset_sec, 'baseline_vol': baseline_vol}}))
                    except Exception:
                        pass
                return offset_sec
        else:
            candidate_start_ms = None
            sustain_accum = 0
        prev_vol = vol
        off += step_ms

    # Bounded search window where we expect first speech for main passes
    start_bound_ms = 800
    end_bound_ms = min(len(audio), 4000)
    if end_bound_ms <= start_bound_ms + step_ms:
        end_bound_ms = min(len(audio), start_bound_ms + 2000)

    # Pass 1: plain spectral VAD (conservative)
    off = start_bound_ms
    while off < end_bound_ms:
        chunk = audio[off : off + window_ms]
        if _is_speech_like(chunk, sample_rate):
            offset_sec = min(4.0, float(off) / 1000.0)
            if os.environ.get('VAD_DEBUG') == '1':
                try:
                    print(json.dumps({'vad_onset': {'stage': 'B1', 'offset_sec': offset_sec}}))
                except Exception:
                    pass
            return offset_sec
        off += step_ms

    # Pass 2: rising-volume + spectral guard sustained >= 300ms
    sustain_needed = 300  # ms
    sustain_accum = 0
    candidate_start_ms: Optional[int] = None
    # Keep short history of previous 500ms to compute delta in speech ratio
    history: List[Tuple[float, float]] = []  # list of (speech_ratio, volume)
    off = start_bound_ms
    while off < end_bound_ms:
        chunk = audio[off : off + window_ms]
        metrics = _analyze_audio_chunk(chunk, sample_rate)
        if metrics is None:
            sr, vol = 0.0, 0.0
        else:
            sr, vol = metrics
        history.append((sr, vol))
        if len(history) > 5:
            history.pop(0)
        prev_sr = float(np.median([h[0] for h in history[:-1]])) if len(history) > 1 else 0.0
        # Conditions
        vol_ok = (vol >= max(0.12, baseline_vol * 2.0))
        sr_ok = (sr >= 0.20) or ((sr - prev_sr) >= 0.05)
        if vol_ok and sr_ok:
            if candidate_start_ms is None:
                candidate_start_ms = off
            sustain_accum += step_ms
            if sustain_accum >= sustain_needed:
                offset_sec = min(4.0, float(candidate_start_ms) / 1000.0)
                if os.environ.get('VAD_DEBUG') == '1':
                    try:
                        print(json.dumps({'vad_onset': {'stage': 'B2', 'offset_sec': offset_sec}}))
                    except Exception:
                        pass
                return offset_sec
        else:
            candidate_start_ms = None
            sustain_accum = 0
        off += step_ms

    # Pass 3: detect_nonsilent fallback within the bounded window
    probe = audio[start_bound_ms:end_bound_ms]
    # If baseline_dbfs is -inf (silence), fallback to overall
    try:
        base_db = baseline_dbfs if np.isfinite(baseline_dbfs) else audio.dBFS
    except Exception:
        base_db = audio.dBFS
    silence_thresh = base_db + 8  # require ~+8dB above baseline (slightly more permissive than before)
    try:
        regions = detect_nonsilent(probe, min_silence_len=300, silence_thresh=silence_thresh)
    except Exception:
        regions = []
    if regions:
        first_start = int(regions[0][0]) + start_bound_ms
        offset_sec = min(4.0, float(first_start) / 1000.0)
        if os.environ.get('VAD_DEBUG') == '1':
            try:
                print(json.dumps({'vad_onset': {'stage': 'C', 'offset_sec': offset_sec}}))
            except Exception:
                pass
        return offset_sec

    return 0.0


def scan_vad_windows(audio_path: str, *, analysis_window_ms: int = 400, step_size_ms: int = 100, max_windows: int = 200):
    """
    Return a list of VAD window metrics for inspection: [{start_sec, speech_ratio, volume, speech_like}].
    """
    audio = AudioSegment.from_mp3(audio_path)
    sample_rate = int(audio.frame_rate)
    out = []
    offset_ms = 0
    count = 0
    while offset_ms < len(audio) and count < max_windows:
        chunk = audio[offset_ms : offset_ms + analysis_window_ms]
        start_sec = float(offset_ms) / 1000.0
        metrics = _analyze_audio_chunk(chunk, sample_rate)
        if metrics is None:
            speech_ratio, volume = 0.0, 0.0
            speech_like = False
        else:
            speech_ratio, volume = metrics
            speech_like = (speech_ratio > 0.43) and (volume > 0.005)
        out.append({
            'start_sec': start_sec,
            'speech_ratio': float(speech_ratio),
            'volume': float(volume),
            'speech_like': bool(speech_like)
        })
        offset_ms += step_size_ms
        count += 1
    return out


