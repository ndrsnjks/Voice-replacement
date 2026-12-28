"""
High‑level helpers that call OpenAI’s APIs for transcription, transcript
cleaning and alignment mapping.  These functions wrap the raw OpenAI calls
and include simple retry logic to handle occasional API failures.
"""

import json
import os
import re
from io import BytesIO
from typing import Any, List, Dict, Optional

from openai import OpenAI

# Instantiate a single OpenAI client. The SDK reads OPENAI_API_KEY from env.
client = OpenAI()

# Regular expression for timestamp parsing in SRT files.  We reuse this in
# parse_srt below.
_TIMESTAMP_RE = re.compile(r"(\d{2}:\d{2}:\d{2},\d{3}) --> \d{2}:\d{2}:\d{2},\d{3}")


def extract_audio(video_path: str, audio_path: str) -> None:
    """
    Extract the audio track from a video using moviepy.  We defer the import
    of VideoFileClip until runtime to avoid heavy imports during cold start.
    """
    from moviepy.editor import VideoFileClip
    with VideoFileClip(video_path) as clip:
        # Use 96 kbps mono to stay under Whisper's 25 MB limit on long videos
        clip.audio.write_audiofile(
            audio_path,
            codec="mp3",
            bitrate="96k",
            ffmpeg_params=["-ac", "1"]
        )


# Legacy SRT transcription removed


def transcribe_verbose(audio_path: str) -> dict:
    """
    Use Whisper to transcribe audio and return verbose JSON with segment timestamps.
    """
    with open(audio_path, 'rb') as f:
        result = client.audio.transcriptions.create(
            model='whisper-1',
            file=f,
            response_format='verbose_json',
            timestamp_granularities=['segment','word']
        )
    try:
        # SDK >= 1.0 returns a pydantic-like object
        return result.model_dump()  # type: ignore[attr-defined]
    except Exception:
        # Fallbacks for other SDK shapes
        try:
            return result if isinstance(result, dict) else json.loads(getattr(result, 'json', lambda: '{}')())
        except Exception:
            return {}


def segments_to_sentences(transcript: dict) -> list:
    """
    Convert Whisper segments into sentence units, merging across segments until
    punctuation (., !, ?) is reached. Timing is distributed proportionally by
    character length across the contributing segments.
    Returns list of { idx, start, end, text }.
    """
    import re as _re
    segs = transcript.get('segments', []) or []
    results = []
    buf_text = ""
    buf_segments = []  # list of (start, end, text)

    def _flush(up_to_text: str = None):
        nonlocal buf_text, buf_segments
        if not buf_segments:
            return
        full_text = buf_text if up_to_text is None else up_to_text
        total_chars = max(1, sum(len(t) for (_s, _e, t) in buf_segments))
        # Sentence start is the start of first contributing segment
        s_start = float(buf_segments[0][0])
        s_end = s_start
        remaining = len(full_text)
        acc = 0
        # Walk segments and consume proportional durations
        for (ss, ee, t) in buf_segments:
            seg_dur = max(0.0, float(ee) - float(ss))
            take = min(len(t), remaining)
            ratio = take / total_chars
            pdur = seg_dur * ratio
            s_end += pdur
            acc += take
            remaining -= take
            if remaining <= 0:
                break
        results.append({ 'idx': len(results) + 1, 'start': s_start, 'end': s_end, 'text': full_text.strip() })
        # Trim buffer content already flushed
        if up_to_text is None or full_text == buf_text:
            buf_text = ""
            buf_segments = []
        else:
            # Keep remainder after full_text
            consumed = len(full_text)
            new_buf_segments = []
            left = consumed
            for (ss, ee, t) in buf_segments:
                if left >= len(t):
                    left -= len(t)
                    continue
                new_t = t[left:]
                new_buf_segments.append((ss, ee, new_t))
                left = 0
            buf_segments = new_buf_segments
            buf_text = "".join(t for (_ss, _ee, t) in buf_segments)

    for seg in segs:
        text = (seg.get('text') or '')
        if not text.strip():
            continue
        s0 = float(seg.get('start', 0.0))
        e0 = float(seg.get('end', 0.0))
        buf_segments.append((s0, e0, text))
        buf_text += text
        # While there is punctuation in the buffer, flush up to the first boundary
        m = _re.search(r'.*?[.!?](\s|$)', buf_text)
        while m:
            flush_text = buf_text[:m.end()].rstrip()
            _flush(flush_text)
            m = _re.search(r'.*?[.!?](\s|$)', buf_text)

    # Flush remainder as a final sentence if any
    if buf_segments:
        _flush()
    return results


def clean_transcript(srt_path: str, txt_path: str) -> None:
    """
    Use ChatGPT to clean a transcript by removing any timestamp/index markers,
    fixing grammar/spelling and preserving key proper nouns. The output is
    written as plain text to txt_path.
    """
    with open(srt_path, 'r', encoding='utf-8') as f:
        srt_content = f.read()
    system_prompt = (
        "You are a transcript editor. Clean the following transcript text by "
        "removing any timestamps or index markers, fixing grammar and spelling, "
        "and ensuring a natural, readable flow. The output should be a single "
        "block of plain text, with paragraphs separated by a blank line. "
        "Crucially, ensure the following proper nouns are spelled correctly "
        "throughout the text: ScreenDub. "
        "Keep the cleaned transcript very close to the original, only making "
        "changes necessary for clarity, grammar, and readability. Avoid long "
        "sentences and maintain the original information order."
    )
    response = client.chat.completions.create(
        model='gpt-4.1',
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": srt_content}
        ],
        temperature=0.6
    )
    cleaned = response.choices[0].message.content
    with open(txt_path, 'w', encoding='utf-8') as out:
        out.write(cleaned)


def summarize_short(text: str) -> str:
    """
    Create a single short sentence summary of the transcript using an efficient
    OpenAI model. Keeps cost low by truncating the input and asking for a
    concise output.
    """
    # Keep prompt small to control cost
    text = (text or "").strip()
    if len(text) > 2500:
        text = text[:2500] + "…"
    prompt = (
        "Summarize the following transcript in one very short sentence (at most 6 words). "
        "Be concrete and neutral. Return only the sentence, no quotes.\n\n" + text
    )
    try:
        resp = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=60,
        )
        out = (resp.choices[0].message.content or "").strip()
        return out
    except Exception as e:
        try:
            print(f"[llm.summarize_short] failed: {e}")
        except Exception:
            pass
        return "Summary unavailable"


# Legacy SRT parsing removed


# Legacy timestamp helper removed


# Legacy SRT-based mapping prompt removed


# Legacy SRT mapping normalization removed


def map_chunks_to_sentences(chunks: List[str], sentences: List[Dict]) -> List[Dict[str, int]]:
    """
    Map cleaned chunks to sentences using structured JSON output and monotonicity.
    Returns list of { chunk: int (1-based), sentence_idx: int (1-based) }.
    """
    total = len(chunks)
    sent_block = "\n".join(f"{s['idx']}: {s['text'][:220]}" for s in sentences)
    chunk_block = "\n".join(f"{i+1}: {t}" for i, t in enumerate(chunks))
    schema = {
        "type": "object",
        "properties": {
            "mapping": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "chunk": {"type": "integer"},
                        "sentence_idx": {"type": "integer"}
                    },
                    "required": ["chunk", "sentence_idx"],
                    "additionalProperties": False
                }
            }
        },
        "required": ["mapping"],
        "additionalProperties": False
    }
    sys_prompt = (
        "You align a clean script (CHUNKS) to a raw transcript split into SENTENCES with timings.\n"
        "For EACH chunk: find the FIRST sentence that introduces the same subject/key info.\n"
        "Enforce monotonicity: sentence_idx must be >= previous. Return ONLY JSON."
    )
    resp = client.chat.completions.create(
        model='gpt-4o-mini',
        messages=[
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": f"SENTENCES:\n{sent_block}\n\nCHUNKS:\n{chunk_block}"}
        ],
        response_format={"type": "json_schema", "json_schema": {"name": "map", "schema": schema, "strict": True}},
        temperature=0.2
    )
    data = resp.choices[0].message.content
    try:
        parsed = json.loads(data)
        mapping = parsed.get('mapping') or []
        # Light validation
        mapping = sorted(mapping, key=lambda x: x.get('chunk', 0))
        prev = 0
        out = []
        for m in mapping:
            c = int(m.get('chunk', 0))
            sidx = int(m.get('sentence_idx', 1))
            if c < 1:
                continue
            sidx = max(prev, max(1, sidx))
            out.append({ 'chunk': c, 'sentence_idx': sidx })
            prev = sidx
        if len(out) != total:
            # Best-effort pad / trim
            out = out[:total]
            while len(out) < total:
                out.append({ 'chunk': len(out)+1, 'sentence_idx': prev or 1 })
        return out
    except Exception:
        # Fallback: naive monotonic mapping to sentence indices
        last = sentences[-1]['idx'] if sentences else 1
        return [{ 'chunk': i+1, 'sentence_idx': min(1+i, last) } for i in range(total)]