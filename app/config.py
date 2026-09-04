import os
from dotenv import load_dotenv

load_dotenv()

API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]
BOT_TOKEN = os.environ["BOT_TOKEN"]
TARGET_CHAT_ID = int(os.environ["TARGET_CHAT_ID"])

CHANNELS = [x.strip() for x in os.environ.get("CHANNELS", "").split(",") if x.strip()]

VK_ENABLED = os.environ.get("VK_ENABLED", "false").lower() == "true"
VK_TOKEN = os.environ.get("VK_TOKEN", "")
VK_GROUPS = [x.strip().lstrip("@") for x in os.environ.get("VK_GROUPS", "").split(",") if x.strip()]
VK_POLL_INTERVAL = float(os.environ.get("VK_POLL_INTERVAL", "3"))

AUTONOMERA777_MONITOR_POLL_INTERVAL = float(
    os.environ.get("AUTONOMERA777_MONITOR_POLL_INTERVAL", "60")
)

SPECNOMER_MONITOR_POLL_INTERVAL = float(
    os.environ.get("SPECNOMER_MONITOR_POLL_INTERVAL", "60")
)

POSTGRES_HOST = os.environ.get("POSTGRES_HOST", "postgres")
POSTGRES_PORT = int(os.environ.get("POSTGRES_PORT", "5432"))
POSTGRES_DB = os.environ["POSTGRES_DB"]
POSTGRES_USER = os.environ["POSTGRES_USER"]
POSTGRES_PASSWORD = os.environ["POSTGRES_PASSWORD"]
DATABASE_URL = f"postgresql://{POSTGRES_USER}:{POSTGRES_PASSWORD}@{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}"

ALBUM_WAIT_SECONDS = float(os.environ.get("ALBUM_WAIT_SECONDS", "1.5"))

SPECNOMER_API_URL = os.getenv(
    "SPECNOMER_API_URL",
    "http://specnomer:8000",
)

PLATE_AI_URL = os.getenv(
    "PLATE_AI_URL",
    "http://plate-ai:8003"
)

BASENUM_API_URL = os.getenv(
    "BASENUM_API_URL",
    "http://basenum:8005",
)

ENABLE_REGION_FILTER = (
    os.getenv(
        "ENABLE_REGION_FILTER",
        "true",
    ).lower()
    == "true"
)

# Конкретные коды регионов, объявления по которым отправляются в
# бота — более узкий список, чем REGION_GROUPS (app/pricing/
# region_groups.py, тот используется для поиска рыночных аналогов,
# а не для решения "слать ли уведомление").
ALLOWED_REGIONS = {
    x.strip()
    for x in os.getenv(
        "ALLOWED_REGIONS",
        "77,97,99,177,197,199,777,50,90,150,190,750,790",
    ).split(",")
    if x.strip()
}

ENABLE_DIGIT_MEDIAN = (
    os.getenv(
        "ENABLE_DIGIT_MEDIAN",
        "true",
    ).lower()
    == "true"
)

ENABLE_LETTER_MEDIAN = (
    os.getenv(
        "ENABLE_LETTER_MEDIAN",
        "true",
    ).lower() == "true"
)

ENABLE_SERIES_MEDIAN = (
    os.getenv(
        "ENABLE_SERIES_MEDIAN",
        "true",
    ).lower() == "true"
)

# Объявления дешевле этой цены не показываются боту вообще —
# отсекает опечатки/шуточные объявления по несколько рублей
# (см. min: 1 / min: 320 в similarity-сервисе).
MIN_POST_PRICE = int(
    os.getenv(
        "MIN_POST_PRICE",
        "98000",
    )
)

DIGIT_RATIO = float(
    os.getenv(
        "DIGIT_RATIO",
        "1.20",
    )
)

LETTER_RATIO = float(
    os.getenv(
        "LETTER_RATIO",
        "1.15",
    )
)

OPENROUTER_URL = os.getenv("OPENROUTER_URL")

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")

OPENROUTER_MODEL = os.getenv(
    "OPENROUTER_MODEL",
    "google/gemma-4-26b-a4b-it:free",
)