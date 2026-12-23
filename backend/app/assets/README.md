# Backend assets

Files the preview builder (`app/ai/protection.py`) loads by path. Nothing here depends on fonts installed in the
Docker image.

- `fonts/DejaVuSans-Bold.ttf`: the watermark and badge font (Bitstream Vera / DejaVu licence, see
  `fonts/LICENSE-DejaVu.txt`).
- `showpic-logo.png` (optional, not included): a transparent PNG of the ShowPic logo. When this file exists,
  previews tile the logo (white, 28 % opacity) in place of the `WATERMARK_TEXT` text (default `SHOWPIC`). The badge
  in the bottom-right corner always uses the text.

After adding or changing the logo, raise `PREVIEW_VERSION` in `app/ai/protection.py` (older previews are then rebuilt
when they are next requested), or rebuild every preview at once:

```bash
docker compose exec worker celery -A app.workers.celery_app call maintenance.build_previews --kwargs '{"force": true}'
```
