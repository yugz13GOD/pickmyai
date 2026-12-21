"""User requirements: questionnaire schema, normalisation, and free-text parsing.

Questionnaire answers (all optional) are mapped onto 11 capability weights (0..3) that the
recommender scores plans against.
"""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from .catalog import CAP_IDS

Need = int  # 0 = not needed, 1 = nice to have, 2 = important, 3 = must have

PROFESSIONS = ["student", "developer", "data_analyst", "researcher", "creator", "office", "writer", "personal"]
INTEGRATIONS = ["google", "microsoft", "x", "github", "vscode", "jetbrains", "terminal", "slack", "cursor", "browser"]

# Default needs by profession, used where the user didn't rate a need.
PROFESSION_PRIORS: dict[str, dict[str, int]] = {
    "student": {"study": 3, "writing": 2, "research": 2, "academic": 2},
    "developer": {"coding": 3, "agents": 2, "reasoning": 2, "writing": 1},
    "data_analyst": {"data_analysis": 3, "documents": 2, "reasoning": 2, "coding": 1},
    "researcher": {"web_research": 3, "academic": 3, "reasoning": 2, "documents": 2},
    "creator": {"images": 3, "video": 2, "writing": 2},
    "office": {"office": 3, "writing": 2, "documents": 2},
    "writer": {"writing": 3, "web_research": 1, "documents": 1},
    "personal": {"writing": 2, "voice": 1, "web_research": 1},
}


class Needs(BaseModel):
    writing: Need = 0
    coding: Need = 0
    agents: Need = 0          # AI agents & automation
    research: Need = 0        # research & academic
    academic: Need = 0
    images: Need = 0
    video: Need = 0
    documents: Need = 0       # document generation / long files
    data_analysis: Need = 0
    reasoning: Need = 0
    web_research: Need = 0    # web browsing & deep research
    voice: Need = 0
    office: Need = 0

    @field_validator("*", mode="before")
    @classmethod
    def clamp(cls, v):  # noqa: ANN001
        try:
            return max(0, min(3, int(round(float(v)))))
        except (TypeError, ValueError):
            return 0


class Answers(BaseModel):
    budget: float = Field(25, ge=0, le=2000, description="Max USD per month across all subscriptions")
    profession: Literal["student", "developer", "data_analyst", "researcher", "creator", "office", "writer", "personal"] = "personal"
    experience: Literal["beginner", "intermediate", "expert"] = "intermediate"
    education_level: Literal["", "high_school", "undergrad", "grad", "phd", "bootcamp"] = ""
    country: str = "US"
    needs: Needs = Field(default_factory=Needs)
    frequency: Literal["light", "regular", "heavy", "extreme"] = "regular"
    integrations: list[str] = Field(default_factory=list)
    billing: Literal["monthly", "annual"] = "monthly"
    avoid_ads: bool = True
    max_subscriptions: int = Field(2, ge=1, le=3)
    text: str = ""

    @field_validator("integrations")
    @classmethod
    def known(cls, v: list[str]) -> list[str]:
        return sorted({i.lower() for i in v if i.lower() in INTEGRATIONS})

    @field_validator("country")
    @classmethod
    def cc(cls, v: str) -> str:
        return (v or "US").strip().upper()[:2] or "US"

    @property
    def is_student(self) -> bool:
        return self.profession == "student" or self.education_level in {"undergrad", "grad", "phd", "high_school", "bootcamp"}

    @property
    def is_college_student(self) -> bool:
        return self.education_level in {"undergrad", "grad", "phd"} or (self.profession == "student" and self.education_level == "")


def to_weights(a: Answers) -> dict[str, int]:
    """Map the user-facing needs onto the catalog's capability axes."""
    n = a.needs.model_dump()
    if not any(n.values()):
        for k, v in PROFESSION_PRIORS.get(a.profession, {}).items():
            n[k] = v
    w = {c: 0 for c in CAP_IDS}
    w["chat"] = n["writing"]
    w["coding"] = n["coding"]
    w["agents"] = n["agents"]
    w["research"] = max(n["web_research"], n["research"], 2 if n["academic"] >= 3 else n["academic"] - 1 if n["academic"] else 0)
    w["reasoning"] = max(n["reasoning"], n["data_analysis"], 1 if n["coding"] >= 3 else 0)
    w["images"] = n["images"]
    w["video"] = n["video"]
    w["voice"] = n["voice"]
    w["files"] = max(n["documents"], n["data_analysis"] - 1 if n["data_analysis"] else 0)
    w["office"] = n["office"]
    w["study"] = max(n["academic"], 2 if a.profession == "student" and n["academic"] == 0 and n["research"] else 0)
    if a.experience == "expert" and w["coding"] >= 2:
        w["agents"] = max(w["agents"], 2)
    if not any(w.values()):
        w["chat"] = 2
    return {k: max(0, min(3, int(v))) for k, v in w.items()}


KEYWORDS = {
    "writing": ["write", "writing", "email", "essay", "blog", "content", "copy", "summar", "translate", "letter", "resume", "brainstorm"],
    "coding": ["code", "coding", "program", "developer", "software", "debug", "python", "javascript", "react", "github", "ide",
               "vs code", "vscode", "cursor", "leetcode", "computer science", "engineer"],
    "web_research": ["research", "sources", "citation", "cite", "news", "fact", "deep research", "browse", "browsing"],
    "academic": ["paper", "papers", "thesis", "literature", "academic", "study", "homework", "exam", "lecture", "course"],
    "reasoning": ["math", "reason", "logic", "proof", "physics", "strategy", "hard problems"],
    "data_analysis": ["data analysis", "analytics", "analyse", "analyze", "spreadsheet", "csv", "sql", "statistics", "dashboard"],
    "images": ["image", "picture", "photo", "art", "logo", "design", "illustrat", "thumbnail", "midjourney", "drawing"],
    "video": ["video", "youtube", "film", "animation", "reel", "tiktok", "clip"],
    "voice": ["voice", "speak", "talk", "language learning", "hands-free"],
    "documents": ["pdf", "document", "docs", "contract", "report", "slides", "presentation"],
    "office": ["gmail", "google docs", "sheets", "workspace", "word", "excel", "powerpoint", "outlook", "office"],
    "agents": ["agent", "automate", "automation", "workflow", "autonomous", "claude code", "codex"],
}


def parse_text(text: str) -> Answers:
    """Deterministic requirements extraction (also the fallback when no LLM is configured)."""
    t = " " + (text or "").lower() + " "
    needs: dict[str, int] = {}
    for need, words in KEYWORDS.items():
        hits = sum(1 for w in words if re.search(r"(?<![a-z])" + re.escape(w), t))
        if hits:
            needs[need] = 3 if hits >= 3 else 2
    if re.search(r"(main(ly)?|mostly|primarily|especially|for work)\s+\w*\s*(cod|program)", t):
        needs["coding"] = 3
    freq = "regular"
    if re.search(r"all day|constantly|every ?day|daily|heavy|power user|hours", t):
        freq = "heavy"
    if re.search(r"non-?stop|all the time|unlimited|never hit (a )?limit", t):
        freq = "extreme"
    if re.search(r"occasional|sometimes|once a week|casual|\blight\b|a few times", t):
        freq = "light"
    budget = 25.0
    money = re.search(r"(?:\$|usd\s?)(\d{1,4}(?:\.\d+)?)|(\d{1,4})\s?(?:\$|dollars|usd|bucks)", t)
    if money:
        budget = float(money.group(1) or money.group(2))
    elif re.search(r"\bfree\b|no money|can'?t pay|zero budget", t):
        budget = 0
    elif re.search(r"cheap|tight budget|affordable|low cost", t):
        budget = 10
    profession = "personal"
    for prof, pat in [("student", r"student|college|university|undergrad|homework"),
                      ("developer", r"developer|software engineer|programmer|\bswe\b|devops"),
                      ("data_analyst", r"data analyst|data scien|analytics"),
                      ("researcher", r"researcher|phd|scientist|academic"),
                      ("creator", r"creator|youtuber|designer|artist|influencer"),
                      ("office", r"manager|consultant|office|marketing|sales|business"),
                      ("writer", r"writer|author|journalist|copywriter|blogger")]:
        if re.search(pat, t):
            profession = prof
            break
    integ = set()
    for key, pat in {"google": r"gmail|google docs|google drive|workspace|android|chromebook",
                     "microsoft": r"\bword\b|excel|outlook|powerpoint|microsoft|windows|teams",
                     "x": r"twitter|\bon x\b|grok", "github": r"github", "vscode": r"vs ?code",
                     "jetbrains": r"jetbrains|intellij|pycharm", "cursor": r"cursor", "terminal": r"terminal|cli\b",
                     "slack": r"slack"}.items():
        if re.search(pat, t):
            integ.add(key)
    a = Answers(budget=min(budget, 2000), profession=profession, frequency=freq, needs=Needs(**needs),
                integrations=sorted(integ), text=text or "",
                billing="annual" if re.search(r"annual|yearly|per year", t) else "monthly",
                avoid_ads=not re.search(r"don'?t mind ads|ads are fine|ads ok", t),
                max_subscriptions=1 if re.search(r"one (subscription|plan|service)|single (subscription|plan)|only one", t) else 2,
                experience="expert" if re.search(r"senior|expert|staff engineer|10\+? years", t)
                else "beginner" if re.search(r"beginner|new to|just starting", t) else "intermediate")
    if profession == "student":
        a.education_level = "grad" if re.search(r"master|grad school|graduate", t) else \
            "phd" if "phd" in t else "high_school" if "high school" in t else "undergrad"
    return a
