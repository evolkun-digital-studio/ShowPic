# Metadata Cleaner – Images, Audio & Video

Removes metadata (GPS/location, camera/device info, dates, title/artist/comment tags,
embedded cover art, chapters, encoder tags) with **zero quality loss**.

| Type  | Formats | Tool | How |
|-------|---------|------|-----|
| Image | JPG, PNG, WEBP | ExifTool | Strips all tags, keeps Orientation + colour profile, pixels untouched |
| Audio | MP3, WAV, FLAC, M4A, AAC, OGG, OPUS, WMA, AIFF | FFmpeg | Lossless remux (`-c copy`), cover art removed |
| Video | MP4, MOV, M4V, MKV, WEBM, AVI, WMV, FLV, 3GP, MPG, TS | FFmpeg (+ ExifTool pass for MP4/MOV) | Lossless remux, GPS/data tracks + chapters removed |

## Output names
Cleaned files are saved/downloaded as the original name plus `_edited`:

```
Delhi6_Post.png   ->  Delhi6_Post_edited.png
My Trip.mp4       ->  My Trip_edited.mp4
song.mp3          ->  song_edited.mp3
```
If a name already exists in `output/`, a number is added (`song_edited_1.mp3`).
Change the text with the `OUTPUT_SUFFIX` environment variable (e.g. `OUTPUT_SUFFIX=_clean`).

## Run locally (Windows)
`.\start.ps1` – installs ExifTool and FFmpeg via winget if missing, then opens http://127.0.0.1:5000.
Files dropped into the `input/` folder are also cleaned automatically.

## Docker / Render
The Dockerfile installs both `exiftool` and `ffmpeg`. Gunicorn timeout is 600 s so large videos finish.
# Metadata-remover-v2
# Metadata-remover-v2
# Metadata-remover-v2
