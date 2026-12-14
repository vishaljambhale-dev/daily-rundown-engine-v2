"""Load rundown_config.toml."""
import tomllib
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parent.parent / "rundown_config.toml"


def load_config(path=CONFIG_PATH) -> dict:
    with open(path, "rb") as fh:
        return tomllib.load(fh)


def all_sections(cfg) -> list[str]:
    return list(cfg["sections"]["order"])


def tiers_for(cfg, section) -> list[str]:
    return list(cfg["tiers"].get(section, ["other"]))
