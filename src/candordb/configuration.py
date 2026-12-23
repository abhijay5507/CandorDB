import os
from pathlib import Path

from dotenv import load_dotenv


def configuration_paths() -> tuple[Path, Path]:
    app_data = Path(os.getenv("APPDATA", Path.home() / ".config")) / "CandorDB" / ".env"
    checkout = Path(__file__).resolve().parents[2] / ".env"
    return app_data, checkout


def load_configuration() -> None:
    for path in configuration_paths():
        if path.is_file():
            load_dotenv(path, override=False)
