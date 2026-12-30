"""Local validation API launcher; does not migrate, seed, enqueue jobs or deploy anything."""
import os
from pathlib import Path
import secrets

from bootstrap_admin import configure

configure("/run/secrets/supabase.env")
key_file = Path("/tmp/drapecam-admin-preview.jwt")
if not key_file.exists():
    with os.fdopen(os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write(secrets.token_urlsafe(48))
os.environ["JWT_SECRET"] = key_file.read_text()
os.environ["OPENAI_API_KEY"] = ""

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, access_log=False)
