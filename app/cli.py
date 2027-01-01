"""Scout from the command line.

    python -m app.cli parse my-cv.pdf              read a CV and show what Scout understood
    python -m app.cli profiles                     list saved profiles
    python -m app.cli confirm PROFILE              confirm a profile's details are right
    python -m app.cli apply --job job.txt          tailored CV, cover letter and email for one posting
                            [--profile PROFILE] [--out FOLDER]
    python -m app.cli reset-password EMAIL         set a new password for someone who forgot theirs
    python -m app.cli make-owner EMAIL             make this account Scout's owner, instead of any other
    python -m app.cli backup                       back up now, and send it to Backblaze if that's set up
    python -m app.cli restore [--day 2027-01-31]   fetch a backup from Backblaze: the newest, or that day's

With more than one account, `parse` needs --account EMAIL to say whose CV it is.
It uses the same database as the web app, so anything made here shows up there too.
Nothing is sent: approve and send emails in the web app.
"""

import argparse
import asyncio
import getpass
import json
import sqlite3
import sys
from pathlib import Path

from fastapi import HTTPException

from app import accounts, backup, cloud, llm, trace, who
from app.config import get_settings
from app.db import connect
from app.profile import repository as profiles
from app.profile import required
from app.profile.models import ProfileOut


def _show(p: ProfileOut) -> None:
    print(f"\n{p.profile.full_name}  (profile {p.id}, {'confirmed' if p.confirmed_at else 'not confirmed yet'})")
    print("Skills: " + (", ".join(p.profile.skills) or "none found"))
    for e, ids in zip(p.profile.experience, p.fact_ids.experience):
        print(f"\n[{ids.id}] {e.title}, {e.company}")
        for text, fid in zip(e.highlights, ids.achievements):
            print(f"  [{fid}] {text}")
    for e, fid in zip(p.profile.education, p.fact_ids.education):
        print(f"\n[{fid}] {e.qualification or 'Studied'}, {e.institution}")


def _profile(conn, wanted: str | None) -> ProfileOut:
    found = profiles.list_all(conn)
    if wanted:
        found = [p for p in found if p.id.startswith(wanted)]
    if len(found) != 1:
        raise SystemExit("No profile found. Run: python -m app.cli parse my-cv.pdf" if not found else
                         "Several profiles match. Choose one with --profile:\n" + "\n".join(f"  {p.id}  {p.profile.full_name}" for p in found))
    return found[0]


def _account(conn, email: str | None) -> str:
    """The account to work for: the one named, or the only one. "" before anyone has signed up."""
    if email:
        if not (row := accounts.by_email(conn, email)):
            raise SystemExit(f"There's no account with the email {email}.")
        return row["id"]
    ids = [r["id"] for r in conn.execute("SELECT id FROM users")]
    if len(ids) > 1:
        raise SystemExit("Scout has several accounts. Say whose CV this is with --account EMAIL.")
    return ids[0] if ids else ""


def _reset_password(conn, email: str) -> None:
    if not (row := accounts.by_email(conn, email)):
        raise SystemExit(f"There's no account with the email {email}.")
    password = getpass.getpass("New password (at least 8 characters): ")
    if not 8 <= len(password) <= 200:
        raise SystemExit("Not changed. Use at least 8 characters.")
    if password != getpass.getpass("Type it again: "):
        raise SystemExit("Not changed. The two didn't match.")
    accounts.set_password(conn, row["id"], password)
    print(f"Password changed for {row['email']}. They're signed out everywhere and can sign in with the new one.")


async def _parse(conn, path: Path) -> None:
    from app.profile.router import read_cv

    source_type, text, profile = await read_cv(path.read_bytes())
    p = profiles.create(conn, source_type=source_type, raw_text=text, profile=profile)
    _show(p)
    print(f"\nIf all of that is right, run: python -m app.cli confirm {p.id}\nTo correct it, open the web app.")


async def _apply(conn, job_file: Path, wanted: str | None, out: Path) -> None:
    from app.cover_letters.models import CoverLetterRequest
    from app.cover_letters.render import render as render_letter
    from app.cover_letters.router import create as write_letter
    from app.discovery.models import AddJobRequest
    from app.discovery.router import add_job
    from app.outreach.models import OutreachRequest
    from app.outreach.queue import create as draft_email
    from app.tailoring.models import TailorRequest
    from app.tailoring.render import filename, render
    from app.tailoring.router import create as tailor_cv

    p = _profile(conn, wanted)
    who.become(who.owner_of(conn, p.id))
    job = await add_job(p.id, AddJobRequest(text=job_file.read_text(encoding="utf-8-sig")), conn)
    print(f"{job.title} at {job.company or 'an unnamed company'}\nTailoring your CV...")
    cv = await tailor_cv(p.id, TailorRequest(job_id=job.id), conn)
    print("Writing the cover letter...")
    letter = await write_letter(p.id, CoverLetterRequest(job_id=job.id), conn)
    print("Writing the email...")
    email = await draft_email(p.id, OutreachRequest(job_id=job.id), conn)

    out.mkdir(parents=True, exist_ok=True)
    files = {filename(cv.cv, f): render(cv.cv, f) for f in ("pdf", "docx")}
    files |= {filename(letter.letter, f, kind="Cover_Letter"): render_letter(letter.letter, f) for f in ("pdf", "docx")}
    files["email.txt"] = f"To: {email.to or '(add a recipient)'}\nSubject: {email.subject}\n\n{email.body}\n".encode()
    files["fact-check.json"] = json.dumps({"cv": cv.report.model_dump(), "letter": letter.report.model_dump(),
                                           "email": email.report.model_dump()}, indent=2, ensure_ascii=False).encode()
    for name, data in files.items():
        (out / name).write_bytes(data)
        print(f"  {out / name}")
    for note in [*cv.report.warnings, *letter.report.warnings, *email.report.hold_reasons, *email.report.warnings]:
        print(f"  Check: {note}")
    print(f"\nThe email is {email.status}. Review it in the web app.")


def _backup(db_path: Path) -> int:
    if not db_path.exists():
        raise OSError(f"there's no database at {db_path}")
    made = backup.make(db_path)
    print(f"Backed up to {made}." if made else "Today's backup is already on this computer.")
    if not cloud.on():
        print("Backblaze isn't set up: add B2_KEY_ID and B2_APPLICATION_KEY to .env.")
    elif sent := cloud.send_newest(backup.folder(db_path)):
        print(f"Encrypted and sent to Backblaze as {sent}.")
    else:
        print("It's already in Backblaze.")
    return 0


def _restore(db_path: Path, day: str | None) -> int:
    if not cloud.on():
        raise cloud.CloudError("Backblaze isn't set up. Add B2_KEY_ID and B2_APPLICATION_KEY to .env.")
    path, live = backup.restore(db_path, day)
    print(f"Fetched, unlocked and checked: {path}")
    print("It's now Scout's database. Start Scout." if live else
          f"Your current database hasn't been changed. To use this one instead, stop Scout, move {db_path} and any {db_path.name}-wal "
          f"and {db_path.name}-shm files out of the way, and copy this to {db_path}.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("parse")
    p.add_argument("file", type=Path)
    p.add_argument("--account", help="email of the account the CV belongs to")
    sub.add_parser("reset-password").add_argument("email")
    sub.add_parser("make-owner").add_argument("email")
    sub.add_parser("profiles")
    sub.add_parser("confirm").add_argument("profile")
    a = sub.add_parser("apply")
    a.add_argument("--job", type=Path, required=True, help="text file holding the job posting")
    a.add_argument("--profile")
    a.add_argument("--out", type=Path, default=Path("data/applications"))
    sub.add_parser("backup")
    sub.add_parser("restore").add_argument("--day", help="such as 2027-01-31; the newest if left out")
    args = parser.parse_args(argv)

    db_path = get_settings().db_path
    if args.command in ("backup", "restore"):  # before connecting, which would make an empty database
        try:
            return _backup(db_path) if args.command == "backup" else _restore(db_path, args.day)
        except (cloud.CloudError, sqlite3.Error, OSError) as exc:
            print(f"Couldn't finish: {exc}", file=sys.stderr)
            return 1
    conn = connect(db_path)
    trace.configure(db_path)
    try:
        if args.command == "parse":
            with who.acting_as(_account(conn, args.account)):
                asyncio.run(_parse(conn, args.file))
        elif args.command == "profiles":
            for p in profiles.list_all(conn):
                print(f"{p.id}  {p.profile.full_name}  {'confirmed' if p.confirmed_at else 'not confirmed'}")
        elif args.command == "confirm":
            p = _profile(conn, args.profile)
            if gaps := required.missing(p.profile):
                raise SystemExit(f"Not confirmed. Fill these in on the web app first: {'; '.join(gaps)}.")
            p = profiles.confirm(conn, p.id)
            print(f"Confirmed {p.profile.full_name}'s details.")
        elif args.command == "reset-password":
            _reset_password(conn, args.email)
        elif args.command == "make-owner":
            user_id = _account(conn, args.email)
            with conn:
                conn.execute("UPDATE users SET is_owner = (id = ?), blocked = blocked AND id != ?", (user_id, user_id))
            print(f"{args.email} is now Scout's owner.")
        else:
            asyncio.run(_apply(conn, args.job, args.profile, args.out))
    except (HTTPException, llm.LLMError, OSError) as exc:
        print(f"Couldn't finish: {getattr(exc, 'detail', exc)}", file=sys.stderr)
        return 1
    finally:
        trace.configure(None)
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
