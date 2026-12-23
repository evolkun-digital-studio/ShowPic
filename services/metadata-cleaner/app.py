import logging
import os
import time
import threading
from flask import Flask, render_template, request, jsonify, send_file, send_from_directory
from werkzeug.utils import secure_filename
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
import zipfile
import io
import uuid
import hmac
import json
import shutil
import subprocess
import tempfile

from cleaner import (process_file, is_supported, INPUT_DIR, OUTPUT_DIR, BASE_DIR,
                     check_exiftool_installed, check_ffmpeg_installed, get_image_info, strip_image_metadata,
                     IMAGE_EXTENSIONS, AUDIO_EXTENSIONS, VIDEO_EXTENSIONS)

app = Flask(__name__)
log = logging.getLogger("metadata-cleaner")


def _exiftool_version():
    """exiftool -ver, or None when exiftool is missing or broken."""
    try:
        r = subprocess.run(['exiftool', '-ver'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


# Startup check: without exiftool every clean fails, so say so once, loudly, instead of one 500 per image
EXIFTOOL_VERSION = _exiftool_version()
if EXIFTOOL_VERSION:
    log.warning("exiftool %s found", EXIFTOOL_VERSION)
else:
    logging.basicConfig()
    log.critical("EXIFTOOL IS MISSING OR BROKEN ('exiftool -ver' failed): /api/clean will refuse every image "
                 "with 503 exiftool_missing until it is installed")

TEMP_UPLOAD_DIR = os.path.join(BASE_DIR, 'temp_uploads')
os.makedirs(TEMP_UPLOAD_DIR, exist_ok=True)

# In-memory store for processing results to show on the UI
processed_history = []
history_lock = threading.Lock()


def wait_until_written(filepath, retries=40, delay=0.5):
    """Wait until the file size stops changing (large videos take a while to copy)."""
    last_size = -1
    while retries > 0:
        try:
            current_size = os.path.getsize(filepath)
            if current_size > 0 and current_size == last_size:
                return
            last_size = current_size
        except OSError:
            pass
        time.sleep(delay)
        retries -= 1


class MediaHandler(FileSystemEventHandler):
    def on_created(self, event):
        if event.is_directory:
            return
        filepath = event.src_path
        if not is_supported(os.path.basename(filepath)):
            return
        wait_until_written(filepath)
        result = process_file(filepath)
        with history_lock:
            result['id'] = str(uuid.uuid4())
            processed_history.insert(0, result)


def start_watcher():
    observer = Observer()
    observer.schedule(MediaHandler(), INPUT_DIR, recursive=False)
    observer.start()
    return observer


@app.route('/')
def index():
    return render_template(
        'index.html',
        exiftool_installed=check_exiftool_installed(),
        ffmpeg_installed=check_ffmpeg_installed(),
        accept=','.join(IMAGE_EXTENSIONS + AUDIO_EXTENSIONS + VIDEO_EXTENSIONS),
    )


@app.route('/upload', methods=['POST'])
def upload():
    files = request.files.getlist('files') or request.files.getlist('images')
    if not files:
        return jsonify({"error": "No file part"}), 400

    results = []
    for file in files:
        if not file.filename:
            continue
        original_name = os.path.basename(file.filename)
        if not is_supported(original_name):
            continue

        # Save once to a temp file (not the watched input folder, so it isn't processed twice)
        safe = secure_filename(original_name) or 'upload'
        temp_path = os.path.join(TEMP_UPLOAD_DIR, f"temp_{uuid.uuid4().hex}_{safe}")
        file.save(temp_path)

        result = process_file(temp_path, original_name)
        with history_lock:
            result['id'] = str(uuid.uuid4())
            processed_history.insert(0, result)
        results.append(result)

    return jsonify(results)


@app.route('/history', methods=['GET'])
def get_history():
    with history_lock:
        return jsonify(processed_history)


@app.route('/download/<path:filename>')
def download(filename):
    # Downloaded with the cleaned name, e.g. "holiday_edited.mp4"
    return send_from_directory(OUTPUT_DIR, filename, as_attachment=True, download_name=filename)


@app.route('/download_zip', methods=['POST'])
def download_zip():
    filenames = (request.json or {}).get('filenames', [])
    if not filenames:
        return jsonify({"error": "No filenames provided"}), 400

    memory_file = io.BytesIO()
    with zipfile.ZipFile(memory_file, 'w') as zf:
        for filename in filenames:
            filename = os.path.basename(filename)
            file_path = os.path.join(OUTPUT_DIR, filename)
            if os.path.exists(file_path):
                zf.write(file_path, filename)

    memory_file.seek(0)
    return send_file(
        memory_file,
        mimetype='application/zip',
        as_attachment=True,
        download_name='cleaned_files_edited.zip'
    )


# ---------------------------------------------------------------- internal API (service-to-service)
# Stateless: never touches processed_history, the INPUT/OUTPUT/FAILED folders or the watchdog.
# Every request works in its own private temp dir that is always deleted. File contents are never logged.

API_IMAGE_TYPES = {'.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.webp': 'image/webp'}
API_MAX_BYTES = 25 * 1024 * 1024
AI_SOURCE_TYPE = 'http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia'
# exiftool groups that describe the file on disk / the tool itself, not metadata stored in the image
_NON_METADATA_GROUPS = ('System:', 'File:', 'ExifTool:', 'Composite:')
# Provenance manifests (C2PA) live in JUMBF boxes; if exiftool could not remove them, refuse to return the file.
# exiftool -G1 reports a manifest under the groups JUMBF, CBOR and Jpeg2000 (the JUMBF box content; only jpg/png/webp
# are accepted, so a Jpeg2000 group can only come from such a box). Verified on gpt-image-2.6 output (2026-12-23):
# 42 tags in JUMBF / CBOR / Jpeg2000, e.g. Jpeg2000:C2PAIconSalt, JUMBF:ActionsDigitalSourceType.
_PROVENANCE_GROUPS = ('JUMBF', 'CBOR', 'Jpeg2000')


def _is_provenance(key):
    """True for a -G1 key ('Group:Tag') that belongs to a C2PA/JUMBF provenance manifest."""
    group, _, tag = key.partition(':')
    return group in _PROVENANCE_GROUPS or tag.upper().startswith('C2PA')


def _api_error(code, message, status):
    return jsonify({"error": code, "message": message}), status


def _authorized():
    expected = os.environ.get('CLEANER_TOKEN', '')
    given = request.headers.get('X-Cleaner-Token', '')
    # No token configured -> refuse everything rather than run an open endpoint
    return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


def _metadata_tags(path):
    """{group:tag: value} for every metadata tag exiftool sees (file-system/tool groups excluded)."""
    result = subprocess.run(['exiftool', '-j', '-G1', '-a', path],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        raise RuntimeError("exiftool could not read the file")
    data = json.loads(result.stdout or '[{}]')[0]
    return {k: v for k, v in data.items()
            if k != 'SourceFile' and not k.startswith(_NON_METADATA_GROUPS)}


@app.route('/healthz')
def healthz():
    return jsonify({"ok": True, "exiftool": check_exiftool_installed()})


@app.route('/api/clean', methods=['POST'])
def api_clean():
    global EXIFTOOL_VERSION
    if not _authorized():
        return _api_error("unauthorized", "Missing or wrong X-Cleaner-Token", 401)
    if not EXIFTOOL_VERSION and not (EXIFTOOL_VERSION := _exiftool_version()):  # re-check: may be installed now
        return _api_error("exiftool_missing", "exiftool is not installed on the cleaner", 503)
    if request.content_length and request.content_length > API_MAX_BYTES + 64 * 1024:
        return _api_error("too_large", "Image exceeds 25 MB", 413)

    upload_file = request.files.get('file')
    if upload_file is None or not upload_file.filename:
        return _api_error("no_file", "Send the image in the multipart field 'file'", 400)
    ext = os.path.splitext(upload_file.filename)[1].lower()
    if ext not in API_IMAGE_TYPES:
        return _api_error("unsupported_type", "Only .jpg .jpeg .png .webp images", 415)
    ai_label = (request.form.get('ai_label') or 'iptc').lower()
    if ai_label not in ('iptc', 'none'):
        return _api_error("bad_ai_label", "ai_label must be 'iptc' or 'none'", 400)

    work_dir = tempfile.mkdtemp(prefix='clean-')
    try:
        # fixed names inside a private dir: the client's file name never reaches the file system or exiftool
        src = os.path.join(work_dir, f"in{ext}")
        dst = os.path.join(work_dir, f"out{ext}")
        upload_file.save(src)
        if os.path.getsize(src) > API_MAX_BYTES:
            return _api_error("too_large", "Image exceeds 25 MB", 413)

        width, height, _fmt = get_image_info(src)
        if width is None:
            return _api_error("unreadable", "Not a readable image", 422)
        tags_before = len(_metadata_tags(src))

        shutil.copyfile(src, dst)
        strip_image_metadata(dst)  # the same exiftool strip the web UI uses
        if ai_label == 'iptc':
            r = subprocess.run(['exiftool', f'-XMP-iptcExt:DigitalSourceType={AI_SOURCE_TYPE}',
                                '-overwrite_original', dst],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            if r.returncode != 0:
                raise RuntimeError("exiftool could not write the AI label")

        out_w, out_h, _ = get_image_info(dst)
        if (out_w, out_h) != (width, height):
            raise RuntimeError(f"resolution changed: {width}x{height} -> {out_w}x{out_h}")
        tags_after = _metadata_tags(dst)
        if any(_is_provenance(k) for k in tags_after):
            raise RuntimeError("provenance (C2PA/JUMBF) data could not be removed")

        with open(dst, 'rb') as f:
            data = io.BytesIO(f.read())  # read before the temp dir is deleted
        resp = send_file(data, mimetype=API_IMAGE_TYPES[ext], download_name=f"clean{ext}")
        resp.headers['X-Width'] = str(out_w)
        resp.headers['X-Height'] = str(out_h)
        resp.headers['X-Tags-Before'] = str(tags_before)
        resp.headers['X-Tags-After'] = str(len(tags_after))
        resp.headers['Cache-Control'] = 'no-store'
        return resp
    except Exception as exc:
        app.logger.warning("api/clean failed: %s", exc)  # error text only, never file contents
        return _api_error("clean_failed", "Could not clean the image", 500)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == '__main__':
    watcher = start_watcher()
    try:
        app.run(host='127.0.0.1', port=5000, debug=False)
    finally:
        watcher.stop()
        watcher.join()
