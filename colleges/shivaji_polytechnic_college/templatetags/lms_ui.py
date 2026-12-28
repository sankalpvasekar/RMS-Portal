"""Shared UI presentation filters for the multi-college LMS templates."""
import re
from django import template

register = template.Library()

_DUAL_BE_LY_RE = re.compile(r"\s*\(\s*BE\s*/\s*LY\s*\)", re.IGNORECASE)
_ANY_LEVEL_SUFFIX_RE = re.compile(r"\s*\(\s*(?:FY|SY|TY|LY|BE|BE\s*/\s*LY)\s*\)\s*$", re.IGNORECASE)


@register.filter(name="clean_sem_name")
def clean_sem_name(value, mode="normal"):
    """Normalize awkward semester labels like 'Semester 8 (BE / LY)' for cleaner UI display."""
    text = str(value or "").strip()
    if not text:
        return ""
    if mode == "compact":
        # Strip trailing class tags when already rendered inside a class/division context.
        return _ANY_LEVEL_SUFFIX_RE.sub("", text).strip()
    # Replace dual '(BE / LY)' suffix with concise clean label.
    return _DUAL_BE_LY_RE.sub("", text).strip()


@register.filter(name="college_initials")
def college_initials(value):
    """Return crisp 1-2 character monogram for an institution name."""
    words = [w for w in re.split(r"[\s\-_/]+", str(value or "").strip()) if w and w.lower() not in {"of", "and", "the", "for", "in"}]
    if not words:
        return "LM"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


@register.filter(name="user_initials")
def user_initials(value):
    """Return 1-2 character avatar initials for a full name."""
    parts = [p for p in str(value or "").strip().split() if p]
    if not parts:
        return "U"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()
