"""Creates the Otto-prefixed contact properties in a HubSpot portal (PRD §11, Week 1).

Run once against a TEST portal first:
  set HUBSPOT_TOKEN=... (private app with crm.schemas.contacts.write)
  .venv/Scripts/python scripts/hubspot_setup.py            # dry run: prints what it would create
  .venv/Scripts/python scripts/hubspot_setup.py --apply    # creates group + missing properties
Existing properties are left untouched.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from otto.config import settings  # noqa: E402
from otto.integrations.hubspot import OTTO_PROPERTIES  # noqa: E402

OPTIONS = {
    "otto_channel": ["Public site", "Microsite"],
    "otto_verification_status": ["Pending verification", "Verified"],
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    if not settings.hubspot_token:
        print("HUBSPOT_TOKEN is not set.")
        return 1
    http = httpx.Client(base_url="https://api.hubapi.com", timeout=15,
                        headers={"Authorization": f"Bearer {settings.hubspot_token}"})
    existing = {p["name"] for p in http.get("/crm/v3/properties/contacts").raise_for_status().json()["results"]}
    groups = {g["name"] for g in http.get("/crm/v3/properties/contacts/groups").raise_for_status().json()["results"]}
    if "otto" not in groups:
        print("create group: otto")
        if a.apply:
            http.post("/crm/v3/properties/contacts/groups", json={"name": "otto", "label": "Otto"}).raise_for_status()
    for name, label, typ, field in OTTO_PROPERTIES:
        if name in existing:
            print(f"exists: {name}")
            continue
        body = {"name": name, "label": label, "type": typ, "fieldType": field, "groupName": "otto"}
        if typ == "enumeration":
            body["options"] = [{"label": o, "value": o} for o in OPTIONS.get(name, [])]
        if typ == "bool":
            body["type"], body["options"] = "enumeration", [{"label": "Yes", "value": "true"}, {"label": "No", "value": "false"}]
        print(f"create: {name} ({body['type']}/{field})")
        if a.apply:
            r = http.post("/crm/v3/properties/contacts", json=body)
            if r.status_code >= 400:
                print(f"  failed: {r.status_code} {r.text[:200]}")
    if not a.apply:
        print("\nDry run. Re-run with --apply to create.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
