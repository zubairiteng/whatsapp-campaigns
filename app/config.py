"""Paths and constants. Every installation keeps its own data (database,
credentials, uploaded images) in the user's profile, so each client who
installs the EXE automatically has a fully separate account and data set."""
import os
import pathlib
import sys

APP_NAME = "WhatsAppCampaigns"


def _data_dir() -> pathlib.Path:
    override = os.environ.get("WACAMP_DATA_DIR")
    if override:
        p = pathlib.Path(override)
    elif os.name == "nt":
        p = pathlib.Path(os.environ.get("APPDATA", str(pathlib.Path.home()))) / APP_NAME
    else:
        p = pathlib.Path.home() / ".whatsapp_campaigns"
    p.mkdir(parents=True, exist_ok=True)
    return p


DATA_DIR = _data_dir()
DB_PATH = DATA_DIR / "app.db"
MEDIA_DIR = DATA_DIR / "media"
MEDIA_DIR.mkdir(exist_ok=True)
LOG_PATH = DATA_DIR / "app.log"

DEFAULT_PORT = int(os.environ.get("WACAMP_PORT", "5055"))
DEFAULT_API_VERSION = "v23.0"
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # WhatsApp limit for images


def resource_path(rel: str) -> pathlib.Path:
    """Works both from source and from a PyInstaller bundle."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return pathlib.Path(base) / rel
    return pathlib.Path(__file__).resolve().parent.parent / rel


# Shown in the app (sidebar, browser tab). Change here if details change.
BRAND = {
    "name": "Tech Hub",
    "email": "rahmat@irp.edu.pk",
    "phone_display": "+92 321 4917181",
    "phone_tel": "+923214917181",
}
