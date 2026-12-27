"""Recognize catalogue restrictions separately from positive dish requests."""

import re
from typing import get_args

from store import ALLERGEN_ALIASES, Allergen, normalize_allergens

LABELS = set(get_args(Allergen)) | set(ALLERGEN_ALIASES) | {"nut", "nuts"}
INGREDIENT = (
    r"\b(?:"
    + "|".join(
        re.escape(k).replace("_", "[-_ ]")
        for k in sorted(LABELS, key=len, reverse=True)
    )
    + r")\b"
)
PREFIX = (
    r"\b(?:no|not|avoid|without|exclude|excluding|bina|hold the|free of|nothing with|"
    r"allerg(?:ic|y|ies) (?:to|with)|intolerant to|sensitive to|"
    r"(?:can'?t|cannot|don'?t|do not|never|won't)\s+"
    r"(?:(?:eat|have|take|tolerate|consume|add|want|include|order|handle)\s+)?)"
    r"\b\s*(?:(?:anything|food|dishes|items|foods|things)\s+)?"
    r"(?:(?:that )?(?:with|containing|contains|made with|has|having)\s+)?"
    r"(?:(?:any|even|the|a|an|traces of)\s+)*"
)
SUFFIX = (
    r"(?:[- ](?:free|mat|nahi|allerg(?:y|ies)|intoleran(?:t|ce)|sensitivity)"
    r"|\s+(?:makes? me (?:sick|ill)|gives? me (?:a reaction|hives)|is forbidden))\b"
)
LIST = INGREDIENT + r"(?:\s*(?:,\s*(?:and |or )?|and|or|&|/)\s*" + INGREDIENT + r")*"
RESTRICTION = re.compile(
    r"(?:"
    + PREFIX
    + r"(?P<before>"
    + LIST
    + r")|(?P<after>"
    + LIST
    + r")"
    + SUFFIX
    + r")"
)
UNVERIFIED = re.compile(
    r"\b(?:allerg\w*|lactose|intoleran\w*|sensitive to|makes? me sick|vegan|sesame|"
    r"mustard|celery|sulphites?|kosher|halal|lupin|kiwi|onions?|garlic)\b"
)


def parse(text):
    """Return remaining request, blocked labels and any unresolved restriction."""
    bans = []

    def exclude(match):
        bans.extend(re.findall(INGREDIENT, match["before"] or match["after"]))
        return " "

    cleaned = RESTRICTION.sub(exclude, text.replace("’", "'"))
    unknown = bool(UNVERIFIED.search(cleaned))
    # An unparsed negation near an allergen is unsafe to interpret as a request.
    for clause in re.split(r"[,.;]|\b(?:order|but|please)\b", cleaned):
        if re.search(INGREDIENT, clause) and re.search(
            r"\b(?:avoid|without|never|can'?t|cannot|don'?t|do not|bina|nahi|mat|free|sick|unsafe|react)\b",
            clause,
        ):
            unknown = True
    # A known first item must not hide an unknown second allergy.
    if bans and re.search(r"\ballerg|\bintoleran", text):
        for match in RESTRICTION.finditer(text):
            tail = text[match.end() :]
            if re.match(
                r"\s*(?:and|or|&)\s+(?!(?:order|add|get|show|find|send|give|i |please)\b)\w",
                tail,
            ):
                unknown = True
    return " ".join(cleaned.split()), normalize_allergens(bans), unknown
