"""
Video post‑processing helpers.  These functions stitch together audio
segments based on an LLM‑derived timeline and merge them back into the
original video.  They are adapted from the user’s original script.
"""

import os
import subprocess
import re
import json
from typing import List, Dict

import numpy as np
from moviepy.editor import VideoFileClip, AudioFileClip, concatenate_videoclips, vfx
from typing import Optional, Callable
import time
from proglog import ProgressBarLogger
from pydub import AudioSegment


_W_RE = re.compile(r"\w+")
def _ffprobe_video_info(path: str) -> Dict:
    """Return basic video stream info via ffprobe: width, height, rotation (tags or Display Matrix), SAR, DAR."""
    try:
        cmd = [
            'ffprobe','-v','error','-select_streams','v:0',
            '-show_entries','stream=width,height,display_aspect_ratio,sample_aspect_ratio,side_data_list:stream_tags=rotate',
            '-of','json', path
        ]
        out = subprocess.check_output(cmd, stderr=subprocess.STDOUT)
        data = json.loads(out.decode('utf-8'))
        streams = data.get('streams') or []
        if streams:
            s = streams[0]
            tags = s.get('tags') or {}
            # Prefer Display Matrix rotation if present; else fall back to tags.rotate
            rotate = 0
            try:
                side_list = s.get('side_data_list') or []
                for sd in side_list:
                    t = (sd.get('side_data_type') or '').lower()
                    if 'display matrix' in t and 'rotation' in sd:
                        r = sd.get('rotation')
                        if isinstance(r, (int, float, str)):
                            rotate = int(float(r))
                            break
            except Exception:
                pass
            if rotate == 0:
                try:
                    rv = tags.get('rotate', 0)
                    rotate = int(rv) if isinstance(rv, (int, str)) else 0
                except Exception:
                    rotate = 0
            return {
                'width': int(s.get('width') or 0),
                'height': int(s.get('height') or 0),
                'rotate': rotate,
                'sar': (s.get('sample_aspect_ratio') or '1:1'),
                'dar': (s.get('display_aspect_ratio') or ''),
            }
    except Exception:
        pass
    return {'width': 0, 'height': 0, 'rotate': 0, 'sar': '1:1', 'dar': ''}



def words_before_punct(caption: str) -> int:
    """Count words in caption before the first '.', '!' or '?'."""
    m = re.search(r'[.!?]', caption)
    if not m:
        return 0
    prefix = caption[:m.start()]
    return len(_W_RE.findall(prefix))


# Legacy SRT-based timeline builder removed


def build_timeline_exact(mapping: List[Dict[str, int]], sentences: List[Dict], audio_chunks: List[AudioSegment], video_duration_sec: float, *, same_sent_pause_ms: int = 220) -> List[Dict[str, float]]:
    """
    Place each chunk at the exact start time of its mapped sentence (ms). If
    multiple chunks map to the same sentence, pack them consecutively with a
    small pause. Ensure monotonic non-overlap, and proportionally compress
    inter-chunk pauses if overshooting video duration.
    mapping: [{ chunk: 1-based, sentence_idx: 1-based }]
    sentences: [{ idx, start(sec), end(sec), text }]
    """
    sent_by_idx = { s['idx']: s for s in sentences }
    ordered = sorted(mapping, key=lambda x: x['chunk'])
    placements: List[Dict[str, float]] = []
    last_end = 0.0
    prev_sentence_idx = None
    for m in ordered:
        ci = m['chunk'] - 1
        if ci < 0 or ci >= len(audio_chunks):
            continue
        seg = audio_chunks[ci]
        if seg is None:
            continue
        sidx = m.get('sentence_idx')
        sent = sent_by_idx.get(sidx)
        if not sent:
            continue
        chunk_dur = float(len(seg))
        base_start = float(sent['start']) * 1000.0
        if prev_sentence_idx == sidx:
            base_start = max(base_start, last_end + same_sent_pause_ms)
        start_ms = max(base_start, last_end)
        end_ms = start_ms + chunk_dur
        placements.append({ 'start': start_ms, 'end': end_ms, 'chunk_index': ci })
        last_end = end_ms
        prev_sentence_idx = sidx

    if not placements:
        return []

    total_ms = placements[-1]['end']
    video_ms = float(video_duration_sec) * 1000.0
    overshoot = total_ms - video_ms
    if overshoot > 0:
        # Compress only inter-chunk pauses
        gaps = []
        for i in range(len(placements) - 1):
            gaps.append(placements[i+1]['start'] - placements[i]['end'])
        if sum(gaps) > 0:
            scale = max(0.0, (sum(gaps) - overshoot) / sum(gaps))
            t = placements[0]['start']
            for i, p in enumerate(placements):
                dur = p['end'] - p['start']
                p['start'] = t
                p['end'] = t + dur
                if i < len(gaps):
                    t = p['end'] + gaps[i] * scale
    return placements


def create_master(audio_chunks: List[AudioSegment], timeline: List[Dict[str, float]], video_duration_sec: float, out_path: str) -> None:
    """
    Create the final audio track by overlaying each audio chunk onto a silent bed
    according to the timeline.  The result is exported as an MP3.
    """
    bed = AudioSegment.silent(int(video_duration_sec * 1000 + 500))
    for t in timeline:
        idx = t['chunk_index']
        seg = audio_chunks[idx]
        if seg is None:
            continue
        bed = bed.overlay(seg, position=int(t['start']))
    bed.export(out_path, format='mp3', bitrate='192k')


def smart_trim_and_mux(timeline: List[Dict[str, float]], video_path: str, audio_path: str, final_video_out: str, *, progress_cb: Optional[Callable[[int], None]] = None) -> None:
    """
    Trim static pauses in the original video based on the timeline and merge the
    new audio into the video.  If no static pauses are found the function
    simply overlays the audio and writes the result.  The final video is
    written to final_video_out.
    """
    video = VideoFileClip(video_path)
    current_video_path = video_path
    # Determine rotation via ffprobe (more reliable than MoviePy metadata)
    info = _ffprobe_video_info(video_path)
    rotate = info.get('rotate', 0) or 0
    was_rotated = rotate in (90, -270, 270, -90, 180, -180)
    
    # Do not rotate frames in Python; handle rotation in ffmpeg at write time
    # If the reader fails to decode the first frame (seen on some phone clips),
    # rewrap/normalize once via ffmpeg and reopen.
    try:
        _ = video.get_frame(0)
    except Exception:
        try:
            tmp_norm = '/tmp/input_rewrapped.mp4'
            vf_parts = []
            if rotate in (90, -270):
                vf_parts.append('transpose=1')
            elif rotate in (270, -90):
                vf_parts.append('transpose=2')
            elif rotate in (180, -180):
                vf_parts.extend(['transpose=2', 'transpose=2'])
            vf_parts.append('setsar=1')
            vf_parts.append('scale=trunc(iw/2)*2:trunc(ih/2)*2')
            vf_filter = ','.join(vf_parts)
            cmd = [
                'ffmpeg','-y','-loglevel','error','-noautorotate',
                '-i', video_path,
                '-vf', vf_filter,
                '-c:v','libx264','-preset','veryfast','-crf','20',
                '-pix_fmt','yuv420p',
                '-metadata:s:v:0','rotate=0',
                '-an', tmp_norm
            ]
            subprocess.run(cmd, check=True)
            try:
                video.close()
            except Exception:
                pass
            video = VideoFileClip(tmp_norm)
            current_video_path = tmp_norm
            was_rotated = False
            rotate = 0
            rotation_vf = None
        except Exception:
            # If rewrap fails, proceed; write may still succeed with filters
            pass
    audio = AudioSegment.from_mp3(audio_path)
    fps = video.fps or 25
    target_fps = 30 if fps is None or fps > 30 else int(fps)
    STATIC_THRESHOLD = 1.0  # Mean squared error threshold to detect static frames

    # Skip static detection for rotated or portrait videos to avoid decoder instability
    try:
        is_portrait = bool(getattr(video, 'h', 0) > getattr(video, 'w', 0))
    except Exception:
        is_portrait = False
    # Build ffmpeg rotation filter chain if rotation metadata present
    rotation_vf = None
    if rotate in (90, -270):
        rotation_vf = 'transpose=1'
    elif rotate in (270, -90):
        rotation_vf = 'transpose=2'
    elif rotate in (180, -180):
        rotation_vf = 'transpose=2,transpose=2'

    if was_rotated or is_portrait:
        # Bypass MoviePy frame iteration entirely: let ffmpeg mux video+audio
        try:
            vf_parts = []
            if rotation_vf:
                vf_parts.append(rotation_vf)
            vf_parts.append('scale=trunc(iw/2)*2:trunc(ih/2)*2')
            vf_parts.append('setsar=1')
            vf_value = ','.join(vf_parts)
            cmd = [
                'ffmpeg','-y','-loglevel','error','-noautorotate',
                '-i', current_video_path,
                '-i', audio_path,
                '-map','0:v:0','-map','1:a:0','-shortest',
                '-vf', vf_value,
                '-r', str(target_fps),
                '-c:v','libx264','-preset','medium','-crf','20',
                '-pix_fmt','yuv420p',
                '-metadata:s:v:0','rotate=0',
                '-c:a','aac','-b:a','160k',
                '-movflags','+faststart',
                final_video_out
            ]
            subprocess.run(cmd, check=True)
        finally:
            try:
                video.close()
            except Exception:
                pass
        return

    # Identify pauses longer than 0.5 seconds between audio segments
    pauses = []
    for i in range(len(timeline) - 1):
        pause_start_sec = timeline[i]['end'] / 1000.0
        pause_end_sec = timeline[i + 1]['start'] / 1000.0
        duration = pause_end_sec - pause_start_sec
        if duration > 0.5:
            pauses.append({"start": pause_start_sec, "end": pause_end_sec, "duration": duration})

    cuts_to_make_sec = []
    for pause in pauses:
        analysis_start = pause['start'] + 0.5
        frames_to_check = np.arange(analysis_start, pause['end'], 8.0 / fps)
        if len(frames_to_check) < 3:
            continue
        static_streak = 0
        for i in range(len(frames_to_check) - 1):
            frame1 = video.get_frame(frames_to_check[i])
            frame2 = video.get_frame(frames_to_check[i + 1])
            mse = np.mean((frame1.astype('float') - frame2.astype('float')) ** 2)
            if mse < STATIC_THRESHOLD:
                static_streak += 1
            else:
                static_streak = 0
            if static_streak >= 3:
                cut_start = frames_to_check[i - 2]
                cut_end = frames_to_check[i + 1]
                cuts_to_make_sec.append((cut_start, cut_end))
                static_streak = 0

    if not cuts_to_make_sec:
        # No static segments found; overlay audio directly and export
        final_clip = video.set_audio(AudioFileClip(audio_path))
        _write_video_safe(final_clip, final_video_out, fps, progress_cb=progress_cb, vf_chain=None, fps_out=target_fps)
        video.close()
        return

    # Build trimmed video and audio in memory
    clips_to_keep = []
    last_cut_end = 0
    for start, end in sorted(cuts_to_make_sec):
        clips_to_keep.append((last_cut_end, start))
        last_cut_end = end
    clips_to_keep.append((last_cut_end, video.duration))

    final_video_clips = [video.subclip(s, e) for s, e in clips_to_keep if s < e]
    trimmed_video = concatenate_videoclips(final_video_clips)
    final_audio_segments = [audio[int(s * 1000):int(e * 1000)] for s, e in clips_to_keep if s < e]
    trimmed_audio = sum(final_audio_segments, start=AudioSegment.silent(duration=0))
    temp_audio_path = '/tmp/temp_trimmed_for_mux.mp3'
    trimmed_audio.export(temp_audio_path, format='mp3')
    final_clip = trimmed_video.set_audio(AudioFileClip(temp_audio_path))
    _write_video_safe(final_clip, final_video_out, fps, progress_cb=progress_cb, vf_chain=None, fps_out=target_fps)
    os.remove(temp_audio_path)
    video.close()


def _write_video_safe(clip, out_path: str, fps: int, *, progress_cb: Optional[Callable[[int], None]] = None, vf_chain: Optional[str] = None, fps_out: Optional[int] = None) -> None:
    """
    Write video with defensive ffmpeg flags to avoid BrokenPipe: enforce even
    dimensions, yuv420p pixel format, baseline profile, limited level, and
    reasonable CRF/bitrate. Fall back to software scaling if needed.
    """
    # Two attempts: first with libx264 defaults + safe params; second fallback
    # with more conservative settings if the first fails.
    # Build filter chain: optional rotation via transpose, always enforce even dims
    scale_filter = 'scale=trunc(iw/2)*2:trunc(ih/2)*2'
    if vf_chain:
        vf_value = f"{vf_chain},{scale_filter}"
    else:
        vf_value = scale_filter
    common_params = ['-vf', vf_value, '-pix_fmt', 'yuv420p']
    class _CallbackLogger(ProgressBarLogger):
        def __init__(self, cb: Optional[Callable[[int], None]]):
            super().__init__()
            self._cb = cb
            self._last = -1
            self._last_ts = 0.0
            self._total = None
            self._index = 0

        # MoviePy/proglog v0.1+ recommends using bars_callback to track progress
        def bars_callback(self, bar, attr, value, old_value=None):
            if not self._cb or bar != 't':
                return
            try:
                if attr == 'total':
                    self._total = int(value) if value is not None else None
                elif attr == 'index':
                    self._index = int(value) if value is not None else self._index
                if self._total:
                    total = max(1, int(self._total))
                    idx = min(self._index, total)
                    pct = int(idx * 100 / total)
                    now = time.time()
                    if pct != self._last and (pct == 100 or pct - self._last >= 1) and (now - self._last_ts) >= 0.25:
                        self._last = pct
                        self._last_ts = now
                        self._cb(pct)
            except Exception:
                pass

        # Fallback for environments emitting aggregated change dicts
        def callback(self, **changes):
            if not self._cb:
                return
            bar = changes.get('bars', {}).get('t')
            if not bar:
                return
            try:
                total = max(1, int(bar.get('total', 1)))
                idx = min(int(bar.get('index', 0)), total)
                pct = int(idx * 100 / total)
                now = time.time()
                if pct != self._last and (pct == 100 or pct - self._last >= 1) and (now - self._last_ts) >= 0.25:
                    self._last = pct
                    self._last_ts = now
                    self._cb(pct)
            except Exception:
                pass

    logger = _CallbackLogger(progress_cb)
    try:
        clip.write_videofile(
            out_path,
            codec='libx264',
            audio_codec='aac',
            fps=(fps_out if fps_out else fps),
            audio_bitrate='160k',
            bitrate='3000k',
            ffmpeg_params=common_params + ['-profile:v', 'high', '-level', '4.0', '-movflags', '+faststart', '-preset', 'medium', '-crf', '20'],
            logger=logger
        )
        return
    except Exception as e:
        try:
            # Fallback: baseline profile, lower bitrate, ultrafast preset
            clip.write_videofile(
                out_path,
                codec='libx264',
                audio_codec='aac',
                fps=(fps_out if fps_out else fps),
                audio_bitrate='128k',
                bitrate='1800k',
                ffmpeg_params=common_params + ['-profile:v', 'baseline', '-level', '3.0', '-movflags', '+faststart', '-preset', 'ultrafast', '-crf', '23'],
                logger=logger
            )
        except Exception as e2:
            # Re-raise the second error for visibility
            raise


def _normalize_orientation(clip: VideoFileClip) -> VideoFileClip:
    """
    If the source has a rotation metadata tag (common for phone videos), bake the
    rotation into pixels so downstream subclips all share a consistent size and
    orientation. Returns a potentially transformed clip.
    """
    try:
        # MoviePy exposes rotation metadata on the video reader when present
        rotate = getattr(getattr(clip, 'reader', None), 'rotation', 0) or 0
    except Exception:
        rotate = 0

    # Normalize 90/270/180 rotations and expand geometry so width/height swap is real
    if rotate in (90, -270):
        return clip.fx(vfx.rotate, 90, resample='bilinear', expand=True)
    if rotate in (270, -90):
        return clip.fx(vfx.rotate, -90, resample='bilinear', expand=True)
    if rotate in (180, -180):
        return clip.fx(vfx.rotate, 180, resample='bilinear', expand=True)
    return clip