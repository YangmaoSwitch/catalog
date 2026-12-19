#!/usr/bin/env python3
"""Validate providers/*.yaml against the schema and build dist/catalog.json."""
import datetime as dt
import json
import pathlib
import re
import sys

import jsonschema
import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCHEMA = json.loads((ROOT / "schema" / "provider.schema.json").read_text(encoding="utf-8"))
validator = jsonschema.Draft202012Validator(SCHEMA, format_checker=jsonschema.FormatChecker())


def entry_problems(data: dict, stem: str) -> list[tuple[str, str]]:
    """What stops the entry of providers/<stem>.yaml from being built, as (location, message); empty when it is fine.

    Every rule an entry must pass is here and nowhere else. The listing agent (scout: scripts/agent_list.py) calls
    this on an entry before it accepts one, so it refuses what this build would refuse. A parsed date in
    `last_verified` is turned into a string in `data`.
    """
    # YAML may parse dates; normalise to strings before validation.
    if isinstance(data.get("last_verified"), (dt.date, dt.datetime)):
        data["last_verified"] = data["last_verified"].isoformat()
    problems = sorted(validator.iter_errors(data), key=lambda e: list(e.path))
    if data.get("id") != stem:
        problems.append(jsonschema.ValidationError(f"id '{data.get('id')}' must match file name '{stem}'"))
    if data.get("api_usable") and not data.get("api"):
        problems.append(jsonschema.ValidationError("api_usable entries need an 'api' block"))
    pattern = (data.get("api") or {}).get("free_pattern")
    if pattern:
        try:
            re.compile(pattern)
        except re.error as ex:  # an invalid pattern would empty the platform's model list in build_models.py
            problems.append(jsonschema.ValidationError(f"api.free_pattern is not a valid regular expression: {ex}"))
    return [("/".join(str(x) for x in p.path) or "<root>", p.message) for p in problems]


def main() -> int:
    errors = 0
    providers = []
    missing_quotes: list[str] = []
    for path in sorted((ROOT / "providers").glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        problems = entry_problems(data, path.stem)
        for i, q in enumerate(data.get("quotas") or []):
            if not q.get("quote") and not q.get("ended") and not data.get("ended") and data.get("status") != "delisted":  # nothing left to compare once the offer is over
                missing_quotes.append(f"{path.stem}#{i}")
        for loc, message in problems:
            print(f"{path.name}: {loc}: {message}", file=sys.stderr)
        errors += len(problems)
        providers.append(data)

    if errors:
        print(f"{errors} error(s)", file=sys.stderr)
        return 1
    # Older entries were listed before `quote` was required; the checker adds quotes when it re-checks them.
    if missing_quotes:
        print(f"note: {len(missing_quotes)} quota(s) still without `quote`: {' '.join(missing_quotes)}", file=sys.stderr)

    # Only platforms usable through the app are listed; others only as a paid promotion (`promoted: true`).
    listed = [p for p in providers if p["status"] != "delisted" and (p.get("api_usable") or p.get("promoted"))]
    # an announced end date that has passed marks the offer as ended (kept and labelled, not removed)
    today = dt.date.today().isoformat()
    for p in listed:
        if p.get("ends") and p["ends"] < today and not p.get("ended"):
            p["ended"] = p["ends"]
    out = {
        "version": 1,
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "count": len(listed),
        "providers": listed,
    }
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    (dist / "catalog.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"ok: {len(listed)} providers -> dist/catalog.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
