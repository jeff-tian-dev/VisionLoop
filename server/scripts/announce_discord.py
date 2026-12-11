"""Draft the "we moved to Discord" announcement and compile every customer email.

Sends nothing to customers unless ``--send`` is given. By default it:

1. Pulls every license row from Supabase and collects unique, non-empty emails
   (all statuses, including revoked/expired — "everyone who ever subscribed").
2. Writes ``announce_recipients.csv`` (one email per line) and
   ``announce_preview.html`` (the rendered email) to the current directory.

Run on the VM::

    sudo -u licapi bash -lc 'set -a; source /etc/license-api.env; set +a; \\
      /opt/license-api/.venv/bin/python -m server.scripts.announce_discord'

Pass ``--active-only`` to skip revoked keys.

Test send (one email to one address via Resend; needs RESEND_API_KEY and
EMAIL_FROM, does not touch Supabase)::

    sudo -u licapi bash -lc 'set -a; source /etc/license-api.env; set +a; \\
      /opt/license-api/.venv/bin/python -m server.scripts.announce_discord \\
      --test-to clashautoloot@gmail.com'

Real send (one email per recipient via Resend's batch API, 100 per request).
``--expect`` must equal the final recipient count or nothing is sent; addresses
already in ``announce_sent.log`` (in --out-dir) are skipped, so reruns are safe::

    ... -m server.scripts.announce_discord --out-dir /var/lib/license-api/announce \\
      --exclude you@example.com --expect 52 --send
"""
from __future__ import annotations

import csv
import hashlib
import os
import time
from typing import Any

import click
import requests

SUBJECT = "Clash Auto Loot has moved to Discord"

# Plain-text version (paste-ready for any mail tool).
TEXT_BODY = """\
Hi there,

You're getting this because you've had a Clash Auto Loot license at some point.

As some of you may have noticed, our GitHub page was taken down a while ago, so any
links you saved there no longer work. Clash Auto Loot is NOT going anywhere.
Development is very much alive and I'm still shipping lots of updates.

From now on, everything happens on our Discord server:

  {discord_url}

Already in the server? Thanks for being there! You can ignore this email.

On Discord you'll find:
  - New releases and download links
  - Patch notes and what's coming next
  - Help and troubleshooting
  - A place to report bugs and request features

Your existing license key keeps working as normal, so you don't need to do anything
with it.

Thanks for sticking with Clash Auto Loot. See you on Discord!

Please do not reply to this email. This inbox isn't monitored.
For questions, email {support_email}.
"""


def build_html(*, discord_url: str, support_email: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>{SUBJECT}</title>
</head>
<body style="margin:0;padding:0;background-color:#f4f4f5;font-family:Arial,sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background-color:#f4f4f5;padding:40px 0;">
    <tr>
      <td align="center">
        <table width="560" cellpadding="0" cellspacing="0" style="background-color:#ffffff;border-radius:8px;padding:32px;max-width:560px;">
          <tr>
            <td>
              <h1 style="color:#c97a00;font-size:22px;margin:0 0 16px 0;">We've moved to Discord!</h1>
              <p style="color:#1a1a1a;font-size:14px;line-height:1.6;margin:0 0 12px 0;">
                Hi there,
              </p>
              <p style="color:#1a1a1a;font-size:14px;line-height:1.6;margin:0 0 12px 0;">
                You're getting this because you've had a <strong>Clash Auto Loot</strong> license at some point.
              </p>
              <p style="color:#1a1a1a;font-size:14px;line-height:1.6;margin:0 0 12px 0;">
                As some of you may have noticed, our GitHub page was taken down a while ago, so any links
                you saved there no longer work. <strong>Clash Auto Loot is not going anywhere.</strong>
                Development is very much alive and I'm still shipping lots of updates.
              </p>
              <p style="color:#1a1a1a;font-size:14px;line-height:1.6;margin:0 0 8px 0;">
                From now on, everything happens on our Discord server:
              </p>
              <div style="text-align:center;margin:24px 0;">
                <a href="{discord_url}"
                   style="display:inline-block;background-color:#5865F2;color:#ffffff;text-decoration:none;
                          font-size:16px;font-weight:bold;padding:14px 28px;border-radius:6px;">
                  Join the Discord
                </a>
                <div style="font-size:12px;color:#666666;margin-top:8px;">
                  or open <a href="{discord_url}" style="color:#5865F2;">{discord_url}</a>
                </div>
              </div>
              <p style="color:#666666;font-size:13px;font-style:italic;line-height:1.6;margin:0 0 20px 0;text-align:center;">
                Already in the server? Thanks for being there! You can ignore this email.
              </p>
              <p style="color:#1a1a1a;font-size:14px;line-height:1.6;margin:0 0 4px 0;">
                <strong>On Discord you'll find:</strong>
              </p>
              <ul style="color:#1a1a1a;font-size:14px;line-height:1.8;margin:0 0 16px 0;padding-left:20px;">
                <li>New releases and download links</li>
                <li>Patch notes and what's coming next</li>
                <li>Help and troubleshooting</li>
                <li>A place to report bugs and request features</li>
              </ul>
              <p style="color:#1a1a1a;font-size:14px;line-height:1.6;margin:0 0 24px 0;">
                Your existing license key keeps working as normal, so you don't need to do anything with it.
                Thanks for sticking with Clash Auto Loot. See you on Discord!
              </p>
              <div style="font-size:12px;color:#666666;border-top:1px solid #e0e0e0;padding-top:16px;">
                Please do not reply to this email. This inbox isn't monitored.<br>
                For questions, email
                <a href="mailto:{support_email}" style="color:#c97a00;">{support_email}</a>.
              </div>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""


def _headers() -> dict[str, str]:
    key = os.environ.get("SUPABASE_ANON_KEY", "")
    if not os.environ.get("SUPABASE_URL") or not key:
        raise click.ClickException(
            "SUPABASE_URL and SUPABASE_ANON_KEY must be set (source /etc/license-api.env)"
        )
    return {"apikey": key, "Authorization": f"Bearer {key}"}


def list_license_rows() -> list[dict[str, Any]]:
    base = os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1/licenses"
    rows: list[dict[str, Any]] = []
    offset, page = 0, 500
    while True:
        r = requests.get(
            base,
            headers=_headers(),
            params={
                "select": "email,status",
                "order": "created_at.asc",
                "limit": str(page),
                "offset": str(offset),
            },
            timeout=60,
        )
        r.raise_for_status()
        batch = r.json()
        rows.extend(batch)
        if len(batch) < page:
            return rows
        offset += page


def compile_emails(rows: list[dict[str, Any]], *, active_only: bool) -> list[str]:
    seen: dict[str, str] = {}
    for row in rows:
        if active_only and row.get("status") == "revoked":
            continue
        email = str(row.get("email") or "").strip()
        if "@" not in email:
            continue
        seen.setdefault(email.lower(), email)
    return sorted(seen.values(), key=str.lower)


def send_test(to: str, *, discord_url: str, support_email: str) -> None:
    api_key = os.environ.get("RESEND_API_KEY", "")
    sender = os.environ.get("EMAIL_FROM", "")
    if not api_key or not sender:
        raise click.ClickException(
            "RESEND_API_KEY and EMAIL_FROM must be set (source /etc/license-api.env)"
        )
    r = requests.post(
        "https://api.resend.com/emails",
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "from": sender,
            "to": [to],
            "reply_to": support_email,
            "subject": f"[TEST] {SUBJECT}",
            "html": build_html(discord_url=discord_url, support_email=support_email),
            "text": TEXT_BODY.format(discord_url=discord_url, support_email=support_email),
        },
        timeout=30,
    )
    if r.status_code not in (200, 201):
        raise click.ClickException(f"Resend error {r.status_code}: {r.text}")
    click.echo(f"Test email sent to {to} from {sender} (id {r.json().get('id')})")


def send_all(
    emails: list[str], *, discord_url: str, support_email: str, sent_log: str
) -> int:
    api_key = os.environ.get("RESEND_API_KEY", "")
    sender = os.environ.get("EMAIL_FROM", "")
    if not api_key or not sender:
        raise click.ClickException(
            "RESEND_API_KEY and EMAIL_FROM must be set (source /etc/license-api.env)"
        )
    html = build_html(discord_url=discord_url, support_email=support_email)
    text = TEXT_BODY.format(discord_url=discord_url, support_email=support_email)
    sent = 0
    for i in range(0, len(emails), 100):
        chunk = emails[i : i + 100]
        idem = "announce-discord-" + hashlib.sha256("\n".join(chunk).encode()).hexdigest()[:40]
        r = requests.post(
            "https://api.resend.com/emails/batch",
            headers={"Authorization": f"Bearer {api_key}", "Idempotency-Key": idem},
            json=[
                {
                    "from": sender,
                    "to": [e],
                    "reply_to": support_email,
                    "subject": SUBJECT,
                    "html": html,
                    "text": text,
                }
                for e in chunk
            ],
            timeout=60,
        )
        if r.status_code not in (200, 201):
            raise click.ClickException(
                f"Resend batch error {r.status_code} after {sent} sent: {r.text}"
            )
        ids = [d.get("id") for d in (r.json().get("data") or [])]
        with open(sent_log, "a", encoding="utf-8") as f:
            for e, mid in zip(chunk, ids + [None] * (len(chunk) - len(ids))):
                f.write(f"{e.lower()}\t{mid}\n")
        sent += len(chunk)
        click.echo(f"Batch {i // 100 + 1}: {len(chunk)} accepted by Resend")
        time.sleep(1)
    return sent


@click.command()
@click.option(
    "--discord-url",
    default="https://discord.gg/JsFeQ9hdN",
    show_default=True,
    help="Permanent Discord invite link.",
)
@click.option("--support-email", default="clashautoloot@gmail.com", show_default=True)
@click.option("--active-only", is_flag=True, help="Skip revoked licenses.")
@click.option("--out-dir", default=".", show_default=True, type=click.Path(file_okay=False))
@click.option("--test-to", default=None, help="Send ONE test email to this address and exit.")
@click.option("--exclude", multiple=True, help="Address to leave out (repeatable).")
@click.option("--expect", type=int, default=None, help="Required recipient count for --send.")
@click.option("--send", "do_send", is_flag=True, help="Actually email every recipient.")
def main(
    discord_url: str,
    support_email: str,
    active_only: bool,
    out_dir: str,
    test_to: str | None,
    exclude: tuple[str, ...],
    expect: int | None,
    do_send: bool,
) -> None:
    """Compile recipients and render the announcement. Sends nothing unless --test-to."""
    if test_to:
        send_test(test_to, discord_url=discord_url, support_email=support_email)
        return
    emails = compile_emails(list_license_rows(), active_only=active_only)
    excluded = {e.strip().lower() for e in exclude}
    emails = [e for e in emails if e.lower() not in excluded]

    os.makedirs(out_dir, exist_ok=True)
    csv_path = os.path.join(out_dir, "announce_recipients.csv")
    html_path = os.path.join(out_dir, "announce_preview.html")
    txt_path = os.path.join(out_dir, "announce_preview.txt")

    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["email"])
        w.writerows([e] for e in emails)
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(build_html(discord_url=discord_url, support_email=support_email))
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write(f"Subject: {SUBJECT}\n\n")
        f.write(TEXT_BODY.format(discord_url=discord_url, support_email=support_email))

    click.echo(f"{len(emails)} unique recipients -> {csv_path}")
    click.echo(f"Preview -> {html_path}, {txt_path}")
    if not do_send:
        click.echo("Nothing was sent.")
        return

    sent_log = os.path.join(out_dir, "announce_sent.log")
    already: set[str] = set()
    if os.path.exists(sent_log):
        with open(sent_log, encoding="utf-8") as f:
            already = {line.split("\t", 1)[0].strip() for line in f if line.strip()}
    if expect is None or expect != len(emails):
        raise click.ClickException(
            f"--expect {expect} does not match {len(emails)} recipients; nothing sent"
        )
    pending = [e for e in emails if e.lower() not in already]
    click.echo(f"{len(already)} already sent, {len(pending)} to send now")
    n = send_all(pending, discord_url=discord_url, support_email=support_email, sent_log=sent_log)
    click.echo(f"Done: {n} emails accepted by Resend. Log -> {sent_log}")


if __name__ == "__main__":
    main()
