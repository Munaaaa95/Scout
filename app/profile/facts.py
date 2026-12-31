"""Stable ids for every role, achievement, school and project, such as exp1-a2.

Code assigns them, never the model. They're stored beside the profile rather than in it, so their
digits can't be mistaken for numbers your CV states when Scout fact-checks a sentence.
An item keeps its id when you reword or move it; a removed id is never used again.
"""

import re
from difflib import SequenceMatcher

from pydantic import BaseModel

from app.profile.models import CVProfile, FactIds, RoleIds

SAME = 0.6  # how alike two wordings must be to count as the same item, edited


class FoundFact(BaseModel):
    id: str
    text: str


def norm(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def _match(new: list[str], old: list[str]) -> list[int | None]:
    """For each new text, the index of the old one it continues: exact wording first, then the closest."""
    out: list[int | None] = [None] * len(new)
    free = set(range(len(old)))
    for i, text in enumerate(new):
        j = next((j for j in sorted(free) if norm(old[j]) == norm(text)), None)
        if j is not None:
            out[i] = j
            free.discard(j)
    pairs = sorted(((SequenceMatcher(None, norm(new[i]), norm(old[j])).ratio(), -i, -j)
                    for i in range(len(new)) if out[i] is None for j in free), reverse=True)
    for ratio, i, j in pairs:
        if ratio >= SAME and out[-i] is None and -j in free:
            out[-i] = -j
            free.discard(-j)
    return out


def assign(profile: CVProfile, old_profile: CVProfile | None = None, old: FactIds | None = None) -> FactIds:
    old_profile = old_profile if old else None
    ids = FactIds(next=dict(old.next) if old else {})

    def new_id(prefix: str) -> str:
        ids.next[prefix] = ids.next.get(prefix, 0) + 1
        return f"{prefix}{ids.next[prefix]}"

    def keep(texts: list[str], old_texts: list[str], old_ids: list[str], prefix: str) -> list[str]:
        return [old_ids[j] if j is not None and j < len(old_ids) else new_id(prefix) for j in _match(texts, old_texts)]

    def roles(p: CVProfile) -> list[str]:
        return [f"{e.title} {e.company}" for e in p.experience]

    old_roles = roles(old_profile) if old_profile else []
    for e, j in zip(profile.experience, _match(roles(profile), old_roles)):
        known = old.experience[j] if j is not None and j < len(old.experience) else None
        role_id = known.id if known else new_id("exp")
        ids.experience.append(RoleIds(id=role_id, achievements=keep(
            e.highlights, old_profile.experience[j].highlights if known else [], known.achievements if known else [], f"{role_id}-a")))
    ids.education = keep([e.institution for e in profile.education],
                         [e.institution for e in old_profile.education] if old_profile else [], old.education if old else [], "edu")
    ids.projects = keep([p.name for p in profile.projects],
                        [p.name for p in old_profile.projects] if old_profile else [], old.projects if old else [], "proj")
    return ids


def locate(quote: str, profile: CVProfile, ids: FactIds) -> FoundFact | None:
    """The achievement, role, school or project a quote comes from."""
    q = norm(quote)
    if len(q) < 4:
        return None
    for e, r in zip(profile.experience, ids.experience):
        for text, fid in zip(e.highlights, r.achievements):
            if q in norm(text) or norm(text) and norm(text) in q:
                return FoundFact(id=fid, text=text)
    for e, r in zip(profile.experience, ids.experience):
        if q in norm(f"{e.title} at {e.company}") or norm(e.company) and norm(e.company) in q:
            return FoundFact(id=r.id, text=f"{e.title} at {e.company}")
    for p, fid in zip(profile.projects, ids.projects):
        if q in norm(f"{p.name} {p.description or ''}"):
            return FoundFact(id=fid, text=p.name)
    for e, fid in zip(profile.education, ids.education):
        if q in norm(f"{e.qualification or ''} {e.institution}") or q in norm(f"{e.institution} {e.qualification or ''}"):
            return FoundFact(id=fid, text=e.institution)
    return None
