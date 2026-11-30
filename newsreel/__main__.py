"""Command line:
  python -m newsreel run   --account ai_tech            # morning job
  python -m newsreel run   --account ai_tech --fixture tests/fixtures/sample_videos.json --no-send
  python -m newsreel slot  --account ai_tech --cron "52 6 * * *"   # reminder / auto-post
  python -m newsreel slot  --account ai_tech --slot 2
  python -m newsreel check                              # test keys + get Telegram chat id
"""
import argparse

from . import pipeline
from .util import setup_logging


def main():
    setup_logging()
    p = argparse.ArgumentParser(prog="newsreel")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--account", default="ai_tech")
    r.add_argument("--fixture", help="use saved scripts instead of live news (testing)")
    r.add_argument("--no-send", action="store_true", help="don't send to Telegram")
    s = sub.add_parser("slot")
    s.add_argument("--account", default="ai_tech")
    s.add_argument("--slot", type=int)
    s.add_argument("--cron")
    sub.add_parser("check")
    a = p.parse_args()
    if a.cmd == "run":
        pipeline.run(a.account, fixture=a.fixture, send=not a.no_send)
    elif a.cmd == "slot":
        pipeline.slot(a.account, slot_no=a.slot, cron=a.cron)
    else:
        pipeline.check()


if __name__ == "__main__":
    main()
