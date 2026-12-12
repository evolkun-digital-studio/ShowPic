FROM python:3.11-slim

# Install system dependencies: ExifTool (images) + FFmpeg (audio/video)
RUN apt-get update && \
    apt-get install -y --no-install-recommends exiftool ffmpeg && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy requirements and install (versions pinned, gunicorn included)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the rest of the application
COPY . .

# Run as a non-root user; it owns only the app's working folders
RUN useradd --create-home --uid 1000 app && \
    mkdir -p input output failed logs temp_uploads && \
    chown -R app:app input output failed logs temp_uploads
USER app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

# Expose the port the app runs on
EXPOSE 5000

# Run the web UI using Gunicorn
# Note: This bypasses the `if __name__ == '__main__'` block in app.py,
# which intentionally disables the local folder Watchdog since it's not needed in the cloud!
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "1", "--threads", "4", "--timeout", "600", "app:app"]
