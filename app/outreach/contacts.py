"""How far an email address can be trusted, before anything is sent to it.

Scout looks up whether the address's domain accepts mail, and weighs where the address came
from. It can't tell whether the mailbox itself exists: that needs a paid verifier, or a bounce.
"""

import asyncio
import time

from app.outreach.models import ContactCheck
from app.outreach.research import PREFERRED_LOCALPARTS, WEBMAIL

AUTO_SEND_CONFIDENCE = 60  # auto-send leaves anything below this for you
CACHE_SECONDS = 3600
_cache: dict[str, tuple[float, bool]] = {}


def _lookup(domain: str) -> bool | None:
    """Does the domain accept mail? None if it couldn't be checked."""
    import dns.exception
    import dns.resolver

    try:
        records = dns.resolver.resolve(domain, "MX", lifetime=6)
        return any(str(r.exchange).strip(".") for r in records)  # a lone "." means "no mail here"
    except dns.resolver.NXDOMAIN:
        return False
    except dns.resolver.NoAnswer:
        try:  # without MX records, mail goes to the domain's own address
            dns.resolver.resolve(domain, "A", lifetime=6)
            return True
        except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
            return False
        except dns.exception.DNSException:
            return None
    except dns.exception.DNSException:
        return None


async def accepts_mail(domain: str) -> bool | None:
    found = _cache.get(domain)
    if found and time.monotonic() - found[0] < CACHE_SECONDS:
        return found[1]
    result = await asyncio.to_thread(_lookup, domain)
    if result is not None:
        _cache[domain] = (time.monotonic(), result)
    return result


async def check(address: str, source: str | None) -> ContactCheck:
    local, domain = address.strip().lower().rsplit("@", 1)
    ok = await accepts_mail(domain)
    if ok is False:
        return ContactCheck(status="invalid", confidence=0, detail=f"{domain} doesn't accept email. Check the spelling.")
    if ok is None:
        return ContactCheck(status="unknown", confidence=20, detail=f"Couldn't check whether {domain} accepts email.")
    if source in ("you", "your list"):
        return ContactCheck(status="valid", confidence=60, detail=f"You gave this address, and {domain} accepts email.")
    if domain in WEBMAIL:
        return ContactCheck(status="risky", confidence=40, detail="A free webmail address, not the company's own. Check it's genuine.")
    where = "the job posting" if source == "job posting" else "the company's own website"
    return ContactCheck(status="valid", confidence=85 if PREFERRED_LOCALPARTS.search(local) else 70,
                        detail=f"Printed on {where}, and {domain} accepts email.")
