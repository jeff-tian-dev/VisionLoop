"""Extend every eligible license by a fixed number of days (admin).

Uses the same path as ``extend_license``: timed keys update Postgres only;
subscription-backed keys set Stripe ``trial_end`` first, then Postgres.

Skips revoked keys, lifetime keys (no expiry and no Stripe subscription), and
expired database-only keys. Pass ``--include-expired`` to also give lapsed
timed keys 7 days from now.

Preview on the VM::

    sudo -u licapi bash -lc 'set -a; source /etc/license-api.env; set +a; \\
      /opt/license-api/.venv/bin/python -m server.scripts.extend_all_licenses --days 7'

Apply::

    sudo -u licapi bash -lc 'set -a; source /etc/license-api.env; set +a; \\
      /opt/license-api/.venv/bin/python -m server.scripts.extend_all_licenses --days 7 --apply'
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from typing import Any

import click
import requests

from server.license_extend import ExtendError, extend_license, parse_expires, result_to_dict


def _headers() -> dict[str, str]:
    url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    key = os.environ.get("SUPABASE_ANON_KEY", "")
    if not url or not key:
        raise ExtendError(
            "missing_credentials",
            "SUPABASE_URL and SUPABASE_ANON_KEY must be set (source /etc/license-api.env)",
        )
    return {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }


def _rest_base() -> str:
    return os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1"


def list_licenses() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    offset = 0
    page = 500
    while True:
        r = requests.get(
            _rest_base() + "/licenses",
            headers=_headers(),
            params={
                "select": "license_key,status,expires_at,stripe_subscription_id",
                "order": "created_at.asc",
                "limit": str(page),
                "offset": str(offset),
            },
            timeout=60,
        )
        r.raise_for_status()
        batch = r.json()
        if not isinstance(batch, list):
            raise ExtendError("list_failed", "Unexpected licenses list response", details={"body": batch})
        rows.extend(batch)
        if len(batch) < page:
            return rows
        offset += page


def _skip_reason(row: dict[str, Any], *, now: datetime, include_expired: bool) -> str | None:
    key = str(row.get("license_key") or "").strip()
    if not key:
        return "missing_key"
    if row.get("status") == "revoked":
        return "revoked"
    sub_id = str(row.get("stripe_subscription_id") or "").strip()
    expires = parse_expires(row.get("expires_at"))
    if expires is None and not sub_id:
        return "lifetime"
    if not include_expired and not sub_id and expires is not None and expires <= now:
        return "expired"
    return None


@click.command()
@click.option("--days", type=int, required=True, help="Whole days to add to each eligible license.")
@click.option(
    "--apply",
    "do_apply",
    is_flag=True,
    help="Write Stripe and Postgres. Without this flag the command only previews.",
)
@click.option(
    "--include-expired",
    is_flag=True,
    help="Also extend expired database-only keys (new expiry is now + days).",
)
def main(days: int, do_apply: bool, include_expired: bool) -> None:
    """Extend every non-revoked, non-lifetime license; sync Stripe subscriptions."""
    if days <= 0:
        raise click.UsageError("--days must be positive")

    dry_run = not do_apply
    now = datetime.now(timezone.utc)
    try:
        rows = list_licenses()
    except ExtendError as exc:
        click.echo(json.dumps({"error": exc.code, "message": exc.message, **exc.details}, indent=2))
        sys.exit(1)

    skipped: list[dict[str, str]] = []
    results: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []

    for row in rows:
        key = str(row.get("license_key") or "").strip()
        reason = _skip_reason(row, now=now, include_expired=include_expired)
        if reason is not None:
            skipped.append({"key": key, "reason": reason})
            continue
        try:
            result = extend_license(key=key, days=days, dry_run=dry_run)
        except ExtendError as exc:
            failed.append({"key": key, "error": exc.code, "message": exc.message, **exc.details})
            continue
        except Exception as exc:
            failed.append({"key": key, "error": "unexpected", "message": str(exc)})
            continue
        results.append(result_to_dict(result))

    payload = {
        "dry_run": dry_run,
        "days": days,
        "include_expired": include_expired,
        "total": len(rows),
        "extended": len(results),
        "skipped": len(skipped),
        "failed": len(failed),
        "skip_reasons": _count_reasons(skipped),
        "results": results,
        "skipped_keys": skipped,
        "failures": failed,
    }
    click.echo(json.dumps(payload, indent=2, default=str))
    if failed:
        sys.exit(1)


def _count_reasons(skipped: list[dict[str, str]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in skipped:
        reason = row["reason"]
        counts[reason] = counts.get(reason, 0) + 1
    return counts


if __name__ == "__main__":
    main()
