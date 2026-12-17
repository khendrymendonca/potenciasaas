import json
import os
import sys
from pathlib import Path
from dotenv import load_dotenv

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))
else:
    BASE_DIR = Path(__file__).resolve().parent
    BUNDLE_DIR = BASE_DIR

DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)

load_dotenv(BASE_DIR / ".env")

SETTINGS_FILE = DATA_DIR / "settings.json"
APP_VERSION = "1.0.0"
GITHUB_REPO = "khendrymendonca/potenciasaas"


def load_settings() -> dict:
    """Carrega configurações persistidas localmente, com fallback para variáveis de ambiente."""
    default_cred = BASE_DIR / "credentials.json"
    if not default_cred.exists() and (BUNDLE_DIR / "credentials.json").exists():
        default_cred = BUNDLE_DIR / "credentials.json"
    elif not default_cred.exists() and (BASE_DIR.parent / "credentials.json").exists():
        default_cred = BASE_DIR.parent / "credentials.json"
    cred_file_path = os.getenv("GOOGLE_CREDENTIALS_FILE", str(default_cred))
    raw_cred_json = os.getenv("GOOGLE_CREDENTIALS_JSON", "").strip()
    if raw_cred_json and not Path(cred_file_path).exists():
        try:
            Path(cred_file_path).write_text(raw_cred_json, encoding="utf-8")
        except OSError:
            pass

    defaults = {
        "storage_mode": os.getenv("STORAGE_MODE", "sheets"),
        "spreadsheet_id": os.getenv("GOOGLE_SPREADSHEET_ID", "1TrS7spjByJS1tWb5d1pWhUeVlOSpz81vxxmnw5Pm9jI"),
        "credentials_file": cred_file_path,
        "excel_source_path": os.getenv(
            "EXCEL_SOURCE_PATH",
            r"C:\Users\khendry.mendonca\Desktop\Fechamento de Caixa Ultra Turbo - 2026.xlsx",
        ),
        "default_motoboy_pct": 75.0,
    }
    if SETTINGS_FILE.exists():
        try:
            saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            defaults.update({k: v for k, v in saved.items() if v is not None})
        except (json.JSONDecodeError, OSError):
            pass
    return defaults


def save_settings(updates: dict) -> dict:
    """Salva configurações no arquivo JSON local."""
    current = load_settings()
    current.update(updates)
    SETTINGS_FILE.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    return current
