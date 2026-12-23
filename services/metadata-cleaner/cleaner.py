import os
import json
import shutil
import subprocess
import logging
from PIL import Image, ImageFile

# Allow loading truncated images
ImageFile.LOAD_TRUNCATED_IMAGES = True

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INPUT_DIR = os.path.join(BASE_DIR, 'input')
OUTPUT_DIR = os.path.join(BASE_DIR, 'output')
FAILED_DIR = os.path.join(BASE_DIR, 'failed')
LOGS_DIR = os.path.join(BASE_DIR, 'logs')

for d in [INPUT_DIR, OUTPUT_DIR, FAILED_DIR, LOGS_DIR]:
    os.makedirs(d, exist_ok=True)

# Text added to every cleaned file name:  photo.jpg -> photo_edited.jpg
# Can be changed with the OUTPUT_SUFFIX environment variable.
OUTPUT_SUFFIX = os.environ.get('OUTPUT_SUFFIX', '_edited')

IMAGE_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.webp')
AUDIO_EXTENSIONS = ('.mp3', '.wav', '.flac', '.m4a', '.aac', '.ogg', '.opus', '.wma', '.aiff', '.aif')
VIDEO_EXTENSIONS = ('.mp4', '.mov', '.m4v', '.mkv', '.webm', '.avi', '.wmv', '.flv', '.3gp', '.mpg', '.mpeg', '.ts')
SUPPORTED_EXTENSIONS = IMAGE_EXTENSIONS + AUDIO_EXTENSIONS + VIDEO_EXTENSIONS

# Setup logging
log_file = os.path.join(LOGS_DIR, 'processing.log')
logger = logging.getLogger('MetadataCleaner')
logger.setLevel(logging.INFO)
if not logger.handlers:
    fh = logging.FileHandler(log_file, encoding='utf-8')
    fh.setFormatter(logging.Formatter('%(asctime)s - %(message)s'))
    logger.addHandler(fh)


# ---------------------------------------------------------------- helpers

def get_file_type(filename):
    ext = os.path.splitext(filename)[1].lower()
    if ext in IMAGE_EXTENSIONS:
        return 'image'
    if ext in AUDIO_EXTENSIONS:
        return 'audio'
    if ext in VIDEO_EXTENSIONS:
        return 'video'
    return None


def is_supported(filename):
    return get_file_type(filename) is not None


def get_unique_filename(directory, filename):
    base, ext = os.path.splitext(filename)
    counter = 1
    new_filename = filename
    while os.path.exists(os.path.join(directory, new_filename)):
        new_filename = f"{base}_{counter}{ext}"
        counter += 1
    return new_filename


def get_output_filename(original_name):
    """photo.jpg -> photo_edited.jpg (photo_edited_1.jpg if that already exists)."""
    base, ext = os.path.splitext(os.path.basename(original_name))
    return get_unique_filename(OUTPUT_DIR, f"{base}{OUTPUT_SUFFIX}{ext}")


def _tool_installed(cmd):
    try:
        subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        return True
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        return False


def check_exiftool_installed():
    return _tool_installed(['exiftool', '-ver'])


def check_ffmpeg_installed():
    return _tool_installed(['ffmpeg', '-version']) and _tool_installed(['ffprobe', '-version'])


def get_image_info(filepath):
    try:
        with Image.open(filepath) as img:
            return img.size[0], img.size[1], img.format
    except Exception:
        return None, None, None


def probe_media(filepath):
    """Return ffprobe JSON (format + streams) or None if unreadable."""
    cmd = ['ffprobe', '-v', 'error', '-print_format', 'json',
           '-show_format', '-show_streams', '-show_chapters', filepath]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        return None
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None
    if not data.get('streams'):
        return None
    return data


def count_metadata_tags(probe):
    """Count user-facing metadata tags (title, artist, GPS, dates, etc.)."""
    count = len(probe.get('format', {}).get('tags', {}) or {})
    count += len(probe.get('chapters', []) or [])
    for s in probe.get('streams', []):
        count += len(s.get('tags', {}) or {})
        if (s.get('disposition') or {}).get('attached_pic'):
            count += 1  # embedded cover art
    return count


def summarize_media(probe):
    fmt = probe.get('format', {})
    duration = float(fmt.get('duration') or 0)
    video = next((s for s in probe['streams']
                  if s.get('codec_type') == 'video'
                  and not (s.get('disposition') or {}).get('attached_pic')), None)
    audio = next((s for s in probe['streams'] if s.get('codec_type') == 'audio'), None)
    return {
        'duration': round(duration, 2),
        'width': video.get('width') if video else None,
        'height': video.get('height') if video else None,
        'video_codec': video.get('codec_name') if video else None,
        'audio_codec': audio.get('codec_name') if audio else None,
        'format_name': fmt.get('format_long_name') or fmt.get('format_name'),
    }


# ---------------------------------------------------------------- dispatcher

def process_file(input_path, original_name=None):
    """Clean any supported file. original_name is the name the user uploaded."""
    filename = original_name or os.path.basename(input_path)
    file_type = get_file_type(filename)
    if file_type == 'image':
        return process_image(input_path, filename)
    if file_type in ('audio', 'video'):
        return process_media(input_path, filename, file_type)
    error_msg = "Unsupported file type."
    handle_failure(input_path, filename, error_msg)
    return {"filename": filename, "status": "ERROR", "error": error_msg}


# ---------------------------------------------------------------- images

def strip_image_metadata(path):
    """Strip everything but keep Orientation and colour profile so it looks identical. Edits `path` in place.
    Shared by the web UI (process_image) and the internal /api/clean endpoint."""
    cmd = [
        'exiftool',
        '-all=',
        '-tagsfromfile', '@',
        '-Orientation',
        '-ICC_Profile',
        '-ColorSpace',
        '-overwrite_original',
        path
    ]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        raise Exception(f"ExifTool error: {result.stderr.strip()}")


def process_image(input_path, original_name=None):
    """
    Remove metadata from an image, verify dimensions, and write to output.
    Returns a dict with processing results.
    """
    filename = original_name or os.path.basename(input_path)

    if not check_exiftool_installed():
        error_msg = "ExifTool is not installed or not in PATH."
        logger.error(f"{filename} | ERROR | {error_msg}")
        handle_failure(input_path, filename, error_msg)
        return {"filename": filename, "file_type": "image", "status": "ERROR", "error": error_msg}

    orig_w, orig_h, orig_fmt = get_image_info(input_path)

    if orig_w is None or orig_h is None:
        error_msg = "Could not read original image dimensions."
        handle_failure(input_path, filename, error_msg)
        return {"filename": filename, "file_type": "image", "status": "ERROR", "error": error_msg}

    output_filename = get_output_filename(filename)
    output_path = os.path.join(OUTPUT_DIR, output_filename)

    try:
        shutil.copy2(input_path, output_path)
        strip_image_metadata(output_path)

        out_w, out_h, out_fmt = get_image_info(output_path)
        if out_w is None or out_h is None:
            raise Exception("Output image corrupted or unreadable.")
        if out_w != orig_w or out_h != orig_h:
            raise Exception(f"Resolution mismatch. Original: {orig_w}x{orig_h}, Output: {out_w}x{out_h}")

        logger.info(f"{filename} -> {output_filename} | {orig_fmt} | {orig_w}x{orig_h} -> {out_w}x{out_h} | Metadata removed | SUCCESS")
        _remove_quietly(input_path)

        return {
            "filename": filename,
            "output_filename": output_filename,
            "file_type": "image",
            "original_format": orig_fmt,
            "original_width": orig_w,
            "original_height": orig_h,
            "output_width": out_w,
            "output_height": out_h,
            "status": "SUCCESS"
        }

    except Exception as e:
        error_msg = str(e)
        _remove_quietly(output_path)
        handle_failure(input_path, filename, error_msg)
        logger.error(f"{filename} | {orig_fmt} | {orig_w}x{orig_h} -> ERROR | Failed | {error_msg}")
        return {"filename": filename, "file_type": "image", "status": "ERROR", "error": error_msg}


# ---------------------------------------------------------------- audio / video

def build_ffmpeg_cmd(input_path, output_path, probe, file_type):
    """
    Lossless remux (-c copy): audio/video data is untouched, only the container
    is rewritten without metadata. Data streams (GPS/timecode tracks) and
    embedded cover art are dropped.
    """
    cmd = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-i', input_path]

    kept = 0
    for s in probe['streams']:
        ctype = s.get('codec_type')
        attached_pic = (s.get('disposition') or {}).get('attached_pic')
        if attached_pic:
            continue  # cover art = metadata
        if ctype == 'data':
            continue  # e.g. GoPro GPS, iPhone location/timecode tracks
        if file_type == 'audio' and ctype != 'audio':
            continue
        if ctype in ('video', 'audio', 'subtitle', 'attachment'):
            cmd += ['-map', f"0:{s['index']}"]
            kept += 1

    if kept == 0:
        raise Exception("No audio or video streams found in file.")

    cmd += [
        '-map_metadata', '-1',        # drop global + stream metadata
        '-map_chapters', '-1',        # drop chapter titles
        '-c', 'copy',                 # no re-encoding -> zero quality loss
        '-fflags', '+bitexact',       # don't write "encoder=Lavf..." tag
        '-flags:v', '+bitexact',
        '-flags:a', '+bitexact',
    ]

    ext = os.path.splitext(output_path)[1].lower()
    if ext in ('.mp4', '.mov', '.m4v', '.m4a', '.3gp'):
        cmd += ['-movflags', '+faststart']
    if ext == '.mp3':
        cmd += ['-id3v2_version', '0', '-write_id3v1', '0', '-write_xing', '0']

    cmd.append(output_path)
    return cmd


def process_media(input_path, original_name=None, file_type=None):
    filename = original_name or os.path.basename(input_path)
    file_type = file_type or get_file_type(filename)

    if not check_ffmpeg_installed():
        error_msg = "FFmpeg is not installed or not in PATH (needed for audio/video)."
        logger.error(f"{filename} | ERROR | {error_msg}")
        handle_failure(input_path, filename, error_msg)
        return {"filename": filename, "file_type": file_type, "status": "ERROR", "error": error_msg}

    probe_in = probe_media(input_path)
    if probe_in is None:
        error_msg = f"Could not read {file_type} file (corrupted or unsupported)."
        handle_failure(input_path, filename, error_msg)
        return {"filename": filename, "file_type": file_type, "status": "ERROR", "error": error_msg}

    orig = summarize_media(probe_in)
    tags_before = count_metadata_tags(probe_in)

    output_filename = get_output_filename(filename)
    output_path = os.path.join(OUTPUT_DIR, output_filename)

    try:
        cmd = build_ffmpeg_cmd(input_path, output_path, probe_in, file_type)
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if result.returncode != 0:
            raise Exception(f"FFmpeg error: {result.stderr.strip()[-500:]}")

        # Second pass with ExifTool (if available) to wipe any XMP/vendor atoms left behind
        ext = os.path.splitext(output_path)[1].lower()
        if ext in ('.mp4', '.mov', '.m4v', '.m4a', '.3gp') and check_exiftool_installed():
            subprocess.run(['exiftool', '-all=', '-overwrite_original', output_path],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        probe_out = probe_media(output_path)
        if probe_out is None:
            raise Exception("Output file corrupted or unreadable.")
        out = summarize_media(probe_out)
        tags_after = count_metadata_tags(probe_out)

        if file_type == 'video' and (out['width'], out['height']) != (orig['width'], orig['height']):
            raise Exception(f"Resolution mismatch. Original: {orig['width']}x{orig['height']}, "
                            f"Output: {out['width']}x{out['height']}")
        if orig['duration'] and abs(out['duration'] - orig['duration']) > 1.0:
            raise Exception(f"Duration mismatch. Original: {orig['duration']}s, Output: {out['duration']}s")

        logger.info(f"{filename} -> {output_filename} | {file_type.upper()} | {orig['duration']}s | "
                    f"tags {tags_before} -> {tags_after} | Metadata removed | SUCCESS")
        _remove_quietly(input_path)

        res = {
            "filename": filename,
            "output_filename": output_filename,
            "file_type": file_type,
            "original_format": orig['format_name'],
            "duration": out['duration'],
            "video_codec": out['video_codec'],
            "audio_codec": out['audio_codec'],
            "tags_removed": max(tags_before - tags_after, 0),
            "status": "SUCCESS"
        }
        if file_type == 'video':
            res.update({
                "original_width": orig['width'], "original_height": orig['height'],
                "output_width": out['width'], "output_height": out['height'],
            })
        return res

    except Exception as e:
        error_msg = str(e)
        _remove_quietly(output_path)
        handle_failure(input_path, filename, error_msg)
        logger.error(f"{filename} | {file_type.upper()} -> ERROR | Failed | {error_msg}")
        return {"filename": filename, "file_type": file_type, "status": "ERROR", "error": error_msg}


# ---------------------------------------------------------------- misc

def _remove_quietly(path):
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except Exception:
        pass


def handle_failure(input_path, filename, error_msg):
    failed_filename = get_unique_filename(FAILED_DIR, os.path.basename(filename))
    failed_path = os.path.join(FAILED_DIR, failed_filename)
    try:
        if os.path.exists(input_path):
            shutil.move(input_path, failed_path)
        with open(f"{failed_path}.error.txt", "w", encoding='utf-8') as f:
            f.write(error_msg)
    except Exception as e:
        logger.error(f"Could not move {filename} to failed directory: {e}")
