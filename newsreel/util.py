import datetime as dt
import json
import logging
import os
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

log = logging.getLogger("newsreel")


def setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


def now_ist() -> dt.datetime:
    return dt.datetime.now(IST)


def today_ist() -> str:
    return now_ist().strftime("%Y-%m-%d")


def load_account(account_id: str) -> dict:
    path = ROOT / "config" / f"{account_id}.yaml"
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    cfg["_path"] = str(path)
    return cfg


def env(name: str, default=None, required=False):
    val = os.environ.get(name, "").strip() or default
    if required and not val:
        raise RuntimeError(f"Missing setting: {name} (add it in GitHub -> Settings -> Secrets)")
    return val


def write_json(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def retry(fn, tries=3, wait=4, what="request"):
    last = None
    for i in range(tries):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            last = e
            log.warning("%s failed (%s/%s): %s", what, i + 1, tries, e)
            time.sleep(wait * (i + 1))
    raise last


def hex_rgb(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
