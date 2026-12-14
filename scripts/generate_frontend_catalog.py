#!/usr/bin/env python3
"""Check the card/integration model catalog contract (5.16.0).

The card no longer embeds the model list: it receives entries from the
integration (ha_vacuum_water_monitor/profile_catalog, built by
profile_catalog.py from validated backend records). This check keeps both
shipped card copies free of an embedded list, keeps their generic entry equal
to the integration's, and builds the whole catalog once so a broken record
fails here rather than in a browser. ``--check`` is kept for CI compatibility;
without it the script prints the catalog size.
"""
import argparse
import importlib
import json
import re
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "custom_components/ha_vacuum_water_monitor"
_package = types.ModuleType("vwm_frontend_catalog_pkg")
_package.__path__ = [str(PKG)]
sys.modules.setdefault("vwm_frontend_catalog_pkg", _package)
profile_catalog = importlib.import_module("vwm_frontend_catalog_pkg.profile_catalog")


def build_client_catalog():
    return profile_catalog.build_client_catalog()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--json", action="store_true", help="print the whole catalog as the integration serves it")
    args = parser.parse_args()
    client = build_client_catalog()
    if args.json:
        from vwm_frontend_catalog_pkg import profiles
        aliases = dict(profiles._catalog_indexes(profiles.CATALOG))
        print(json.dumps({"profiles": client, "aliases": aliases, "complete": True}, ensure_ascii=False))
        return
    for key, entry in client.items():
        if key != "generic" and not (entry.get("label") and entry.get("profile_descriptor")):
            raise SystemExit(f"Catalog entry {key} is incomplete")
    for target in (ROOT / "ha-vacuum-water-monitor.js", PKG / "www/ha-vacuum-water-monitor.js"):
        match = re.search(r"const CALIBRATION_DATA = (\{.*?\n\});", target.read_text(), re.S)
        if not match:
            raise SystemExit(f"{target.name}: CALIBRATION_DATA not found")
        embedded = json.loads(match.group(1))
        if embedded != {"generic": profile_catalog.GENERIC}:
            raise SystemExit(f"{target}: the card must embed only the generic entry, equal to the integration's")
    print(f"Frontend catalog contract PASS ({len(client) - 1} models served by the integration)")


if __name__ == "__main__":
    main()
