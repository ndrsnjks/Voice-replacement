"""
Orchestrate the end‑to‑end processing workflow.  This module defines three
entry points corresponding to the supported phases: full, preprocess and
synthesize.  Each function downloads the input from Google Cloud Storage,
runs the appropriate subset of steps and uploads the resulting artifacts
before notifying the Rails backend via the callback URL.
"""

import json
import os
import time
from typing import Dict, Any, List

from pydub import AudioSegment

import re

import llm
import audio_analysis
import tts
import video as video_utils
from gcs_io import download_gsuri, upload_file_to_gsuri
from callbacks import send_callback


def _probe_minutes(video_path: str) -> int:
    """
    Probe the duration of a video and convert to a whole number of minutes,
    rounding up. Ensures at least 1 minute to account for very short clips.
    """
    from moviepy.editor import VideoFileClip
    with VideoFileClip(video_path) as clip:
        seconds = clip.duration or 0
    return max(1, int((seconds + 59) // 60))


def process_full(job_id: str, input_uri: str, options: Dict[str, Any], callback_url: str) -> None:
    """
    Run the entire pipeline in one go: download, extract audio, transcribe,
    clean, generate speech, align, stitch and mux.  When finished, uploads
    all artifacts to GCS and notifies the Rails app of completion.
    """
    bucket = os.environ.get('GCS_BUCKET')
    if not bucket:
        raise ValueError('GCS_BUCKET environment variable is required')
    job_prefix = f"jobs/{job_id}"
    input_local = '/tmp/input_video'
    download_gsuri(input_uri, input_local)
    # Preprocessing: 0-20%
    send_callback(callback_url, { 'status': 'running', 'artifacts_json': { 'progress': 0 } })

    # Preflight: estimate minutes and ask Rails if the user has enough credits.
    minutes_needed = _probe_minutes(input_local)
    resp = send_callback(callback_url, {
        'status': 'preflight',
        'minutes_needed': minutes_needed
    })
    if not (isinstance(resp, dict) and resp.get('ok')):
        # Early exit without doing any paid work
        send_callback(callback_url, {
            'status': 'error',
            'error_text': 'Insufficient credits for requested minutes'
        })
        return

    # Preprocess: extract audio, transcribe (verbose), clean transcript
    audio_path = '/tmp/extracted_audio.mp3'
    txt_path = '/tmp/clean_transcript.txt'
    llm.extract_audio(input_local, audio_path)
    send_callback(callback_url, { 'status': 'running', 'artifacts_json': { 'progress': 7 } })
    transcript_data = llm.transcribe_verbose(audio_path)
    # Derive first word start (seconds) if available and overwrite first sentence start later
    first_word_start = None
    try:
        words = (transcript_data.get('words') or [])
        if words:
            first_word_start = float(words[0].get('start', 0.0))
    except Exception:
        first_word_start = None
    send_callback(callback_url, { 'status': 'running', 'artifacts_json': { 'progress': 15 } })
    # VAD removed per spec; rely on first-word timestamp only
    # Clean the raw transcript text directly from verbose JSON
    raw_text = (transcript_data.get('text') or '') if isinstance(transcript_data, dict) else ''
    # Reuse existing cleaner to keep consistency
    with open('/tmp/_temp_from_verbose.txt', 'w', encoding='utf-8') as _tmp:
        _tmp.write(raw_text)
    # Use the existing cleaner by converting to a faux SRT flow if needed
    # For simplicity, reuse clean_transcript on SRT is skipped; write raw_text to txt
    with open(txt_path, 'w', encoding='utf-8') as f:
        f.write(raw_text)
    send_callback(callback_url, { 'status': 'running', 'artifacts_json': { 'progress': 20 } })

    # Read cleaned transcript
    with open(txt_path, encoding='utf-8') as f:
        text = f.read().strip()

    # Check if transcript review is required
    check_transcript = options.get('check_transcript', False)
    if check_transcript:
        # Upload the clean transcript for review
        bucket = os.environ.get('GCS_BUCKET')
        if bucket:
            txt_uri = f"gs://{bucket}/{job_prefix}/pre/clean_transcript.txt"
            upload_file_to_gsuri(txt_path, txt_uri)
        
        # Send callback with awaiting_review status and the clean transcript
        # Include video duration so Rails can enforce credit rules on expiry
        vlen_for_review = get_video_duration(input_local)
        send_callback(callback_url, {
            'status': 'awaiting_review',
            'clean_transcript': text,
            'artifacts_json': { 'progress': 100, 'video_duration_sec': float(vlen_for_review) }
        })
        return  # Exit pipeline here, waiting for user review

    # Start summary generation in parallel so it does not block the critical
    # path. We'll include it in later callbacks when ready.
    from concurrent.futures import ThreadPoolExecutor, TimeoutError
    executor = ThreadPoolExecutor(max_workers=1)
    future_summary = executor.submit(llm.summarize_short, text)
    # TTS: 20-90% (proportional to sentences)
    # Sentences from Whisper segments with timing
    sentences = llm.segments_to_sentences(transcript_data)
    # Overwrite first sentence start with first word timestamp when available
    if first_word_start is not None and len(sentences) > 0:
        try:
            sentences[0]['start'] = float(first_word_start)
        except Exception:
            pass
    # Text chunks for TTS are the timed sentence texts
    sentence_texts = [s['text'] for s in sentences]
    audio_chunks = []
    total_sentences = len(sentences)
    
    for i, sentence in enumerate(sentence_texts):
        chunk = tts.tts([sentence], options)
        audio_chunks.extend(chunk)
        # Progress: 20% + (sentence_index / total_sentences) * 70%
        tts_progress = 20 + int((i + 1) / total_sentences * 70)
        artifacts = { 'progress': tts_progress }
        if future_summary.done():
            try:
                artifacts['summary'] = future_summary.result()
            except Exception:
                artifacts['summary'] = "Summary unavailable"
        send_callback(callback_url, { 'status': 'running', 'artifacts_json': artifacts })
    
    if not any(chunk for chunk in audio_chunks):
        raise RuntimeError("TTS produced no audio chunks")
    # Map chunks to sentences using structured JSON mapping
    try:
        mapping = llm.map_chunks_to_sentences(sentence_texts, sentences)
    except Exception as e:
        # Fallback: monotonic sentence indices
        mapping = [{ 'chunk': i+1, 'sentence_idx': min(i+1, sentences[-1]['idx'] if sentences else 1) } for i in range(len(sentence_texts))]
    # Timeline building: 90-100%
    send_callback(callback_url, { 'status': 'running', 'artifacts_json': { 'progress': 90 } })
    vlen = get_video_duration(input_local)
    # Build exact timeline based on sentence start times; compress pauses on overshoot
    timeline = video_utils.build_timeline_exact(mapping, sentences, audio_chunks, vlen)
    # No global shift; first sentence start already aligned to first word
    # Prepare compact timeline payload for persistence
    # Enrich placements with chunk content for later reuse/debugging
    enriched = []
    for p in timeline:
        idx = int(p['chunk_index'])
        content = sentence_texts[idx] if 0 <= idx < len(sentence_texts) else ''
        enriched.append({ 'start': p['start'], 'end': p['end'], 'chunk_index': idx, 'content': content })
    timeline_payload = {
        'video_duration_sec': vlen,
        'total_chunks': len(audio_chunks),
        'placements': enriched
    }
    master_audio_path = '/tmp/final_aligned_audio.mp3'
    video_utils.create_master(audio_chunks, timeline, vlen, master_audio_path)
    send_callback(callback_url, { 'status': 'running', 'artifacts_json': { 'progress': 100 } })
    # Signal start of rendering phase to UI and reset progress counter
    send_callback(callback_url, { 'status': 'rendering', 'artifacts_json': { 'progress': 0 } })
    # Mux audio and video, trimming static pauses
    # Derive output file name from the original uploaded filename
    # Input objects are named like: <uuid>-YYYYMMDDTHHMMSS-<original_name.ext>
    input_basename = os.path.basename(input_uri).split('?')[0]
    m = re.search(r'-\d{8}T\d{6}-(.+)$', input_basename)
    original_name = m.group(1) if m else input_basename
    original_stem = original_name.rsplit('.', 1)[0] if '.' in original_name else original_name
    output_filename = f"{original_stem}-ScreenDub.mp4"
    final_video_path = f"/tmp/{output_filename}"
    # Drive rendering progress via MoviePy logger -> callback updates
    def _render_progress(pct: int) -> None:
        try:
            send_callback(callback_url, { 'status': 'rendering', 'artifacts_json': { 'progress': int(pct) } })
        except Exception:
            pass
    video_utils.smart_trim_and_mux(timeline, input_local, master_audio_path, final_video_path, progress_cb=_render_progress)

    # Upload artifacts to GCS
    txt_uri = f"gs://{bucket}/{job_prefix}/pre/clean_transcript.txt"
    audio_uri = f"gs://{bucket}/{job_prefix}/final/final_aligned_audio.mp3"
    video_uri = f"gs://{bucket}/{job_prefix}/final/{output_filename}"
    upload_file_to_gsuri(txt_path, txt_uri)
    upload_file_to_gsuri(master_audio_path, audio_uri)
    upload_file_to_gsuri(final_video_path, video_uri)

    artifacts_json = {
        'txt_uri': txt_uri,
        'audio_uri': audio_uri
    }
    # If summary is ready, add it to final artifacts
    try:
        artifacts_json_ready = artifacts_json.copy()
        artifacts_json_ready['summary'] = future_summary.result(timeout=0.01)
    except Exception:
        artifacts_json_ready = artifacts_json
    # Notify Rails that the job is done
    send_callback(callback_url, {
        'status': 'done',
        'output_uri': video_uri,
        'artifacts_json': artifacts_json_ready,
        'seconds_used': int(vlen),
        'timeline': timeline_payload
    })
    # If summary wasn't ready at completion, send a follow-up callback once it is
    if not future_summary.done():
        def _send_late_summary():
            try:
                s = future_summary.result()
            except Exception:
                s = "Summary unavailable"
            send_callback(callback_url, { 'status': 'done', 'artifacts_json': { 'summary': s } })
        import threading
        threading.Thread(target=_send_late_summary, daemon=True).start()


def process_continue(job_id: str, input_uri: str, options: Dict[str, Any], callback_url: str, clean_transcript: str) -> None:
    """
    Continue processing from transcript review stage. Takes the reviewed transcript
    and continues with TTS generation, alignment, and video rendering.
    """
    bucket = os.environ.get('GCS_BUCKET')
    if not bucket:
        raise ValueError('GCS_BUCKET environment variable is required')
    job_prefix = f"jobs/{job_id}"
    input_local = '/tmp/input_video'
    download_gsuri(input_uri, input_local)
    
    # Save the reviewed transcript
    txt_path = '/tmp/clean_transcript.txt'
    with open(txt_path, 'w', encoding='utf-8') as f:
        f.write(clean_transcript)
    
    # Re-extract audio for processing
    audio_path = '/tmp/extracted_audio.mp3'
    llm.extract_audio(input_local, audio_path)
    
    # Re-transcribe to get timing data
    transcript_data = llm.transcribe_verbose(audio_path)
    
    # Start summary generation
    from concurrent.futures import ThreadPoolExecutor
    executor = ThreadPoolExecutor(max_workers=1)
    future_summary = executor.submit(llm.summarize_short, clean_transcript)
    
    # TTS: 10-80% (proportional to sentences)
    # Use the user-edited clean transcript as the text source
    sentences = llm.segments_to_sentences(transcript_data)
    sentence_texts = [s.strip() for s in re.split(r'(?<=[.!?])\s+', clean_transcript or '') if s.strip()]
    audio_chunks = []
    total_sentences = max(1, len(sentences))
    # Guardrails: cap cumulative audio to video duration and limit per-chunk words
    vlen = get_video_duration(input_local)
    max_words = int(float(os.environ.get('TTS_MAX_WORDS_PER_CHUNK', '80')))
    cumulative_ms = 0.0
    
    for i, sentence in enumerate(sentence_texts):
        safe_sentence = _truncate_words(sentence, max_words)
        chunk_list = tts.tts([safe_sentence], options)
        for seg in chunk_list:
            if seg is None:
                continue
            seg_ms = float(len(seg))
            if (cumulative_ms + seg_ms) > (vlen * 1000.0):
                cumulative_ms = vlen * 1000.0
                break
            audio_chunks.append(seg)
            cumulative_ms += seg_ms
        # Progress: 10% + (sentence_index / total_sentences) * 70%
        tts_progress = 10 + int((i + 1) / total_sentences * 70)
        artifacts = { 'progress': tts_progress }
        if future_summary.done():
            try:
                artifacts['summary'] = future_summary.result()
            except Exception:
                artifacts['summary'] = "Summary unavailable"
        send_callback(callback_url, { 'status': 'running', 'artifacts_json': artifacts })
        if cumulative_ms >= (vlen * 1000.0):
            break
    
    if not any(chunk for chunk in audio_chunks):
        raise RuntimeError("TTS produced no audio chunks")
    
    # Map chunks (from edited text) to original audio sentences for timing
    try:
        mapping = llm.map_chunks_to_sentences(sentence_texts, sentences)
    except Exception as e:
        mapping = [{ 'chunk': i+1, 'sentence_idx': min(i+1, sentences[-1]['idx'] if sentences else 1) } for i in range(len(sentence_texts))]
    
    # Timeline building: 80-90%
    send_callback(callback_url, { 'status': 'running', 'artifacts_json': { 'progress': 80 } })
    # Keep sentence texts aligned to generated audio chunk count
    if len(audio_chunks) < len(sentence_texts):
        sentence_texts = sentence_texts[:len(audio_chunks)]
    timeline = video_utils.build_timeline_exact(mapping, sentences, audio_chunks, vlen)
    
    # No VAD-based shift in continue phase
    
    # Prepare timeline payload
    enriched = []
    for p in timeline:
        idx = int(p['chunk_index'])
        content = sentence_texts[idx] if 0 <= idx < len(sentence_texts) else ''
        enriched.append({ 'start': p['start'], 'end': p['end'], 'chunk_index': idx, 'content': content })
    timeline_payload = {
        'video_duration_sec': vlen,
        'total_chunks': len(audio_chunks),
        'placements': enriched
    }
    
    # Create master audio
    master_audio_path = '/tmp/final_aligned_audio.mp3'
    video_utils.create_master(audio_chunks, timeline, vlen, master_audio_path)
    send_callback(callback_url, { 'status': 'running', 'artifacts_json': { 'progress': 90 } })
    
    # Signal start of rendering phase
    send_callback(callback_url, { 'status': 'rendering', 'artifacts_json': { 'progress': 0 } })
    
    # Generate output filename
    input_basename = os.path.basename(input_uri).split('?')[0]
    m = re.search(r'-\d{8}T\d{6}-(.+)$', input_basename)
    original_name = m.group(1) if m else input_basename
    original_stem = original_name.rsplit('.', 1)[0] if '.' in original_name else original_name
    output_filename = f"{original_stem}-ScreenDub.mp4"
    final_video_path = f"/tmp/{output_filename}"
    
    def _render_progress(pct: int) -> None:
        try:
            send_callback(callback_url, { 'status': 'rendering', 'artifacts_json': { 'progress': int(pct) } })
        except Exception:
            pass
    
    video_utils.smart_trim_and_mux(timeline, input_local, master_audio_path, final_video_path, progress_cb=_render_progress)
    
    # Upload artifacts
    txt_uri = f"gs://{bucket}/{job_prefix}/pre/clean_transcript.txt"
    audio_uri = f"gs://{bucket}/{job_prefix}/final/final_aligned_audio.mp3"
    video_uri = f"gs://{bucket}/{job_prefix}/final/{output_filename}"
    upload_file_to_gsuri(txt_path, txt_uri)
    upload_file_to_gsuri(master_audio_path, audio_uri)
    upload_file_to_gsuri(final_video_path, video_uri)
    
    artifacts_json = {
        'txt_uri': txt_uri,
        'audio_uri': audio_uri
    }
    
    # Get summary if ready
    try:
        artifacts_json_ready = artifacts_json.copy()
        artifacts_json_ready['summary'] = future_summary.result(timeout=0.01)
    except Exception:
        artifacts_json_ready = artifacts_json
    
    # Notify completion
    send_callback(callback_url, {
        'status': 'done',
        'output_uri': video_uri,
        'artifacts_json': artifacts_json_ready,
        'seconds_used': int(vlen),
        'timeline': timeline_payload
    })


def process_preprocess(job_id: str, input_uri: str, options: Dict[str, Any], callback_url: str) -> None:
    """
    Run only the preprocessing portion (audio extraction, transcription and
    cleaning).  Upload intermediate artifacts and notify Rails that manual
    review is required.  This is unused in the MVP but included for
    completeness.
    """
    bucket = os.environ.get('GCS_BUCKET')
    job_prefix = f"jobs/{job_id}"
    input_local = '/tmp/input_video'
    download_gsuri(input_uri, input_local)
    audio_path = '/tmp/extracted_audio.mp3'
    txt_path = '/tmp/clean_transcript.txt'
    llm.extract_audio(input_local, audio_path)
    # Transcribe with verbose segments and store raw text as the editable transcript
    transcript_data = llm.transcribe_verbose(audio_path)
    raw_text = (transcript_data.get('text') or '') if isinstance(transcript_data, dict) else ''
    with open(txt_path, 'w', encoding='utf-8') as f:
        f.write(raw_text)
    txt_uri = f"gs://{bucket}/{job_prefix}/pre/clean_transcript.txt"
    upload_file_to_gsuri(txt_path, txt_uri)
    send_callback(callback_url, {
        'status': 'awaiting_review',
        'artifacts_json': {
            'txt_uri': txt_uri
        }
    })


def process_synthesize(job_id: str, input_uri: str, options: Dict[str, Any], callback_url: str) -> None:
    """
    Run only the synthesis portion, assuming the transcript has already been
    cleaned.  Downloads the cleaned transcript from GCS, generates speech,
    aligns it and produces the final video.
    """
    bucket = os.environ.get('GCS_BUCKET')
    job_prefix = f"jobs/{job_id}"
    # Paths for intermediate and final files
    input_local = '/tmp/input_video'
    download_gsuri(input_uri, input_local)
    txt_uri = f"gs://{bucket}/{job_prefix}/pre/clean_transcript.txt"
    txt_local = '/tmp/clean_transcript.txt'
    download_gsuri(txt_uri, txt_local)
    # Read transcript and generate sentences
    with open(txt_local, encoding='utf-8') as f:
        text = f.read().strip()
    sentences_text = [s.strip() for s in re.split(r'(?<=[.!?])\s+', text) if s.strip()]
    audio_chunks = tts.tts(sentences_text, options)
    if not any(chunk for chunk in audio_chunks):
        raise RuntimeError("TTS produced no audio chunks")
    # Build synthetic sentence timings equally spaced across the video
    mapping = [{ 'chunk': i+1, 'sentence_idx': i+1 } for i in range(len(sentences_text))]
    vlen = get_video_duration(input_local)
    synthetic_sentences = []
    if len(sentences_text) > 0:
        step = max(0.0, vlen / max(1, len(sentences_text)))
        t = 0.0
        for i, s in enumerate(sentences_text, start=1):
            synthetic_sentences.append({ 'idx': i, 'start': t, 'end': t + step, 'text': s })
            t += step
    timeline = video_utils.build_timeline_exact(mapping, synthetic_sentences, audio_chunks, vlen)
    enriched_syn = []
    for p in timeline:
        idx = int(p['chunk_index'])
        content = sentences_text[idx] if 0 <= idx < len(sentences_text) else ''
        enriched_syn.append({ 'start': p['start'], 'end': p['end'], 'chunk_index': idx, 'content': content })
    timeline_payload = {
        'video_duration_sec': vlen,
        'total_chunks': len(audio_chunks),
        'placements': enriched_syn
    }
    master_audio_path = '/tmp/final_aligned_audio.mp3'
    video_utils.create_master(audio_chunks, timeline, vlen, master_audio_path)
    # Notify Rails that we are starting the final rendering/muxing step so the
    # UI stepper can move to the "Rendering" stage.
    send_callback(callback_url, { 'status': 'rendering' })
    input_basename = os.path.basename(input_uri).split('?')[0]
    input_stem = input_basename.rsplit('.', 1)[0] if '.' in input_basename else input_basename
    output_filename = f"{input_stem}-ScreenDub.mp4"
    m = re.search(r'-\d{8}T\d{6}-(.+)$', input_basename)
    original_name = m.group(1) if m else input_basename
    original_stem = original_name.rsplit('.', 1)[0] if '.' in original_name else original_name
    output_filename = f"{original_stem}-ScreenDub.mp4"
    final_video_path = f"/tmp/{output_filename}"
    video_utils.smart_trim_and_mux(timeline, input_local, master_audio_path, final_video_path)
    # Upload outputs
    audio_uri = f"gs://{bucket}/{job_prefix}/final/final_aligned_audio.mp3"
    video_uri = f"gs://{bucket}/{job_prefix}/final/{output_filename}"
    upload_file_to_gsuri(master_audio_path, audio_uri)
    upload_file_to_gsuri(final_video_path, video_uri)
    send_callback(callback_url, {
        'status': 'done',
        'output_uri': video_uri,
        'artifacts_json': {
            'audio_uri': audio_uri,
            'txt_uri': txt_uri
        },
        'seconds_used': int(vlen),
        'timeline': timeline_payload
    })


def get_video_duration(video_path: str) -> float:
    """
    Return the duration of the video in seconds.
    """
    from moviepy.editor import VideoFileClip
    with VideoFileClip(video_path) as clip:
        return clip.duration


# Legacy SRT fallback mapping removed


def _parse_time_str_to_seconds(value: str) -> float:
    """Parse time as MM:SS(.sss) or seconds float string into seconds float."""
    try:
        if isinstance(value, (int, float)):
            return float(value)
        s = str(value).strip()
        if ':' in s:
            parts = s.split(':')
            if len(parts) == 2:
                mm = float(parts[0])
                ss = float(parts[1])
                return mm * 60.0 + ss
        return float(s)
    except Exception:
        return 0.0


def _truncate_words(text: str, max_words: int) -> str:
    """Limit text to a maximum number of words to cap TTS chunk length."""
    try:
        if max_words <= 0:
            return ''
        words = (text or '').split()
        if len(words) <= max_words:
            return text or ''
        return ' '.join(words[:max_words])
    except Exception:
        return text or ''


def process_rerun(job_id: str, input_uri: str, options: Dict[str, Any], callback_url: str, edited_timeline_json: str) -> None:
    """
    Rerun pipeline using a user-edited final timeline. We synthesize new audio
    from edited placements' content, place them at the provided start times,
    and then feed through smart trimming/mux to avoid overlaps and keep within
    video duration where possible.
    """
    bucket = os.environ.get('GCS_BUCKET')
    if not bucket:
        raise ValueError('GCS_BUCKET environment variable is required')
    job_prefix = f"jobs/{job_id}"
    input_local = '/tmp/input_video'
    download_gsuri(input_uri, input_local)

    # Preflight minutes/credits check
    send_callback(callback_url, { 'status': 'running', 'artifacts_json': { 'progress': 0 } })
    minutes_needed = _probe_minutes(input_local)
    resp = send_callback(callback_url, { 'status': 'preflight', 'minutes_needed': minutes_needed })
    if not (isinstance(resp, dict) and resp.get('ok')):
        send_callback(callback_url, { 'status': 'error', 'error_text': 'Insufficient credits for requested minutes' })
        return

    # Parse edited timeline JSON
    try:
        etl = json.loads(edited_timeline_json) if isinstance(edited_timeline_json, str) else (edited_timeline_json or {})
    except Exception as e:
        raise ValueError(f'Invalid EDITED_TIMELINE_JSON: {e}')
    placements = (etl or {}).get('placements') or []
    if not placements:
        raise ValueError('Edited timeline has no placements')

    # Prepare summary generation in parallel from edited texts
    from concurrent.futures import ThreadPoolExecutor
    summary_executor = ThreadPoolExecutor(max_workers=1)
    # We'll start the future after collecting texts

    # TTS for each content
    send_callback(callback_url, { 'status': 'running', 'artifacts_json': { 'progress': 10 } })
    texts: List[str] = []
    starts_ms: List[float] = []
    for p in placements:
        # Normalize to ms: numeric values are treated as milliseconds; strings can be MM:SS(.d) or seconds
        start_val = p.get('start')
        if isinstance(start_val, (int, float)):
            start_ms = float(start_val)
        else:
            start_ms = _parse_time_str_to_seconds(start_val) * 1000.0
        starts_ms.append(max(0.0, float(start_ms)))
        texts.append((p.get('content') or '').strip())

    # Start summary once we know texts
    try:
        future_summary = summary_executor.submit(llm.summarize_short, " ".join([t for t in texts if t]))
    except Exception:
        future_summary = None

    audio_chunks = []
    total = max(1, len(texts))
    max_words = int(float(os.environ.get('TTS_MAX_WORDS_PER_CHUNK', '80')))
    cumulative_ms = 0.0
    # Get video duration BEFORE we use it in the generation loop
    vlen = get_video_duration(input_local)
    for i, txt in enumerate(texts):
        safe_text = _truncate_words(txt, max_words)
        chunk_list = tts.tts([safe_text], options)
        for seg in chunk_list:
            if seg is None:
                continue
            seg_ms = float(len(seg))
            if (cumulative_ms + seg_ms) > (vlen * 1000.0):
                cumulative_ms = vlen * 1000.0
                break
            audio_chunks.append(seg)
            cumulative_ms += seg_ms
        prog = 10 + int((i + 1) / total * 70)
        artifacts = { 'progress': prog }
        if future_summary is not None and future_summary.done():
            try:
                artifacts['summary'] = future_summary.result()
            except Exception:
                artifacts['summary'] = "Summary unavailable"
        send_callback(callback_url, { 'status': 'running', 'artifacts_json': artifacts })
        if cumulative_ms >= (vlen * 1000.0):
            break

    if not any(audio_chunks):
        raise RuntimeError('TTS produced no audio chunks')

    # Build timeline directly from edited starts and generated durations
    # Assume one chunk per row; index aligned
    timeline = []
    for i, start in enumerate(starts_ms):
        dur_ms = float(audio_chunks[i].duration_seconds * 1000.0) if i < len(audio_chunks) else 0.0
        timeline.append({ 'chunk_index': i, 'start': start, 'end': start + dur_ms })

    # Prepare payload for persistence (enrich with content)
    enriched = []
    for i, p in enumerate(timeline):
        enriched.append({ 'start': p['start'], 'end': p['end'], 'chunk_index': p['chunk_index'], 'content': texts[i] if i < len(texts) else '' })
    timeline_payload = {
        'video_duration_sec': vlen,
        'total_chunks': len(audio_chunks),
        'placements': enriched
    }

    # Create master audio and run render with trimming/compression safeguards
    master_audio_path = '/tmp/final_aligned_audio.mp3'
    send_callback(callback_url, { 'status': 'running', 'artifacts_json': { 'progress': 90 } })
    send_callback(callback_url, { 'status': 'rendering', 'artifacts_json': { 'progress': 0 } })
    video_utils.create_master(audio_chunks, timeline, vlen, master_audio_path)

    # Output filename based on original upload
    input_basename = os.path.basename(input_uri).split('?')[0]
    m = re.search(r'-\d{8}T\d{6}-(.+)$', input_basename)
    original_name = m.group(1) if m else input_basename
    original_stem = original_name.rsplit('.', 1)[0] if '.' in original_name else original_name
    output_filename = f"{original_stem}-ScreenDub.mp4"
    final_video_path = f"/tmp/{output_filename}"

    def _render_progress(pct: int) -> None:
        try:
            send_callback(callback_url, { 'status': 'rendering', 'artifacts_json': { 'progress': int(pct) } })
        except Exception:
            pass

    video_utils.smart_trim_and_mux(timeline, input_local, master_audio_path, final_video_path, progress_cb=_render_progress)

    # Upload
    audio_uri = f"gs://{bucket}/{job_prefix}/final/final_aligned_audio.mp3"
    video_uri = f"gs://{bucket}/{job_prefix}/final/{output_filename}"
    upload_file_to_gsuri(master_audio_path, audio_uri)
    upload_file_to_gsuri(final_video_path, video_uri)

    # Include summary if ready; otherwise follow up shortly after
    try:
        artifacts_ready = { 'audio_uri': audio_uri }
        if future_summary is not None:
            try:
                artifacts_ready['summary'] = future_summary.result(timeout=0.01)
            except Exception:
                pass
    except Exception:
        artifacts_ready = { 'audio_uri': audio_uri }

    send_callback(callback_url, {
        'status': 'done',
        'output_uri': video_uri,
        'artifacts_json': artifacts_ready,
        'seconds_used': int(vlen),
        'timeline': timeline_payload
    })

    # Late summary follow-up if not yet available
    if future_summary is not None and not future_summary.done():
        import threading
        def _send_late_summary():
            try:
                s = future_summary.result()
            except Exception:
                s = "Summary unavailable"
            send_callback(callback_url, { 'status': 'done', 'artifacts_json': { 'summary': s } })
        threading.Thread(target=_send_late_summary, daemon=True).start()