"""Create a signed pitch-microsite link token (what BD does in the admin console, FR-11).

Example:
  .venv/Scripts/python scripts/make_link.py --company "Acme Motors" --sector Pharma --tier deep --featured cs-onc-launch
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from otto import tokens  # noqa: E402
from otto.config import settings  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--company", required=True)
    p.add_argument("--sector", default=None)
    p.add_argument("--tier", choices=["standard", "deep"], default="standard")
    p.add_argument("--bd-owner", default=None, help="HubSpot owner id of the pitch lead")
    p.add_argument("--featured", nargs="*", default=[])
    p.add_argument("--link-id", default=None)
    p.add_argument("--days", type=int, default=60)
    a = p.parse_args()
    link_id = a.link_id or a.company.lower().replace(" ", "-")
    tok = tokens.sign({"link_id": link_id, "company": a.company, "sector": a.sector, "tier": a.tier,
                       "bd_owner": a.bd_owner, "featured": a.featured}, settings.signing_secret, a.days * 86400)
    print(f"http://localhost:8000/demo/microsite.html?link={tok}")


if __name__ == "__main__":
    main()
