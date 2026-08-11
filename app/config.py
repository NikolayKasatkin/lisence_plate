import os
from dotenv import load_dotenv

load_dotenv()

API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]

BOT_TOKEN = os.environ["BOT_TOKEN"]
TARGET_CHAT_ID = int(os.environ["TARGET_CHAT_ID"])

CHANNELS = [
    x.strip() for x in os.environ.get("CHANNELS", "").split(",") if x.strip()
]

POSTGRES_HOST = os.environ.get("POSTGRES_HOST", "postgres")
POSTGRES_PORT = int(os.environ.get("POSTGRES_PORT", "5432"))
POSTGRES_DB = os.environ["POSTGRES_DB"]
POSTGRES_USER = os.environ["POSTGRES_USER"]
POSTGRES_PASSWORD = os.environ["POSTGRES_PASSWORD"]

DATABASE_URL = (
    f"postgresql://{POSTGRES_USER}:{POSTGRES_PASSWORD}"
    f"@{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}"
)

ALBUM_WAIT_SECONDS = float(os.environ.get("ALBUM_WAIT_SECONDS", "1.5"))
FILES_DIR = "/app/storage/files"

VK_ENABLED = os.environ.get("VK_ENABLED", "false").lower() == "true"
VK_TOKEN = os.environ.get("VK_TOKEN", "")
VK_GROUPS = {
    int(x.strip())
    for x in os.environ.get("VK_GROUPS", "").split(",")
    if x.strip()
}
VK_CALLBACK_BASE_URL = os.environ.get("VK_CALLBACK_BASE_URL", "")


def _parse_mapping(value: str):
    result = {}
    for item in value.split(","):
        item = item.strip()
        if not item:
            continue
        key, sep, val = item.partition(":")
        if sep and key.strip() and val.strip():
            result[int(key.strip())] = val.strip()
    return result


VK_CONFIRMATION_CODES = _parse_mapping(
    os.environ.get("VK_CONFIRMATION_CODES", "")
)
VK_GROUP_SECRETS = _parse_mapping(
    os.environ.get("VK_GROUP_SECRETS", "")
)
