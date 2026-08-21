from __future__ import annotations

import csv
import gzip
from functools import lru_cache
from importlib.resources import files

from .models import WordEntry


# Function words and generic fragments usually produce low-value domains. Users can
# still include them explicitly with --include-stopwords.
STOPWORDS: frozenset[str] = frozenset(
    """
    a an and are as at be been being but by can could did do does doing down each
    either else ever every for from had has have having he her here hers herself
    him himself his how i if in into is it its itself just may me might mine more
    most much must my myself neither no nor not of off on once only or other our
    ours ourselves out over own same she should so some such than that the their
    theirs them themselves then there these they this those through to too under
    until up us very was we were what when where which while who whom why will
    with would you your yours yourself yourselves one two three four five six
    seven eight nine ten thing things stuff item items misc unknown null none
    """.split()
)

# Words that should never be treated as investment recommendations by default.
DISALLOWED_WORDS: frozenset[str] = frozenset(
    {
        "porn",
        "porno",
        "sex",
        "casino",
        "gambling",
        "betting",
        "cocaine",
        "heroin",
        "meth",
        "fentanyl",
    }
)

# Obvious exact-name collisions. This is intentionally conservative and not a
# substitute for a trademark clearance search.
HIGH_RISK_SLDS: frozenset[str] = frozenset(
    {
        "openai",
        "aiopen",
        "chatgptai",
        "aichatgpt",
        "googleai",
        "aigoogle",
        "geminiai",
        "aigemini",
        "metaai",
        "aimeta",
        "microsoftai",
        "aimicrosoft",
        "appleai",
        "aiapple",
        "amazonai",
        "aiamazon",
        "anthropicai",
        "aianthropic",
        "claudeai",
        "aiclaude",
        "nvidiaai",
        "ainvidia",
        "teslaai",
        "aitesla",
        "palantirai",
        "aipalantir",
        "perplexityai",
        "aiperplexity",
        "grokai",
        "aigrok",
        "githubai",
        "aigithub",
        "copilotai",
        "aicopilot",
        "xai",
        "aix",
    }
)

HIGH_RISK_WORDS: frozenset[str] = frozenset(
    {
        "openai",
        "chatgpt",
        "google",
        "gemini",
        "meta",
        "microsoft",
        "apple",
        "amazon",
        "anthropic",
        "claude",
        "nvidia",
        "tesla",
        "palantir",
        "perplexity",
        "grok",
        "github",
    }
)

TECH_CATEGORIES: frozenset[str] = frozenset(
    {"ai", "developer", "data", "security", "infrastructure"}
)
ORG_CATEGORIES: frozenset[str] = frozenset(
    {"mission", "research", "education", "health", "legal"}
)
COMMERCIAL_CATEGORIES: frozenset[str] = frozenset(
    {
        "ai",
        "developer",
        "data",
        "security",
        "legal",
        "finance",
        "health",
        "enterprise",
        "commerce",
        "productivity",
        "infrastructure",
        "industry",
    }
)


@lru_cache(maxsize=1)
def curated_words() -> dict[str, WordEntry]:
    """Load the bundled high-value commercial lexicon."""

    path = files("aidomains.data").joinpath("high_value_words.tsv.gz")
    result: dict[str, WordEntry] = {}
    with path.open("rb") as compressed:
        with gzip.open(compressed, "rt", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle, delimiter="\t")
            for row in reader:
                word = row["word"].strip().lower()
                weight = float(row["commercial_weight"])
                result[word] = WordEntry(
                    word=word,
                    source="curated",
                    quality=0.88 + (0.10 * weight),
                    category=row["category"].strip() or "general",
                    commercial_weight=weight,
                )
    return result
