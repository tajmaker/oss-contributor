import json
import re
from datetime import datetime
from hashlib import sha256
from typing import Literal

from pydantic import BaseModel, Field

from .github import DiscoveryError
from .policies import Rules

CLAIM_LABELS = {"in progress", "work in progress", "claimed", "being worked on"}
CLAIM = re.compile(
    r"\b(?:i(?:['’]m| am) (?:already )?working on|i(?:['’]ll| will) (?:take|work on|fix|implement)|"
    r"(?:can|may|could) i (?:work on|take)|working on (?:this|it)|assign (?:this to )?me)\b"
    r"|(?:^|\s)/(?:assign|claim|take)(?:\s|$)"
    r"|\b(?:я (?:возьмусь|берусь|займусь|работаю над)|назначьте (?:это )?мне)"
    r"|\b(?:me encargo|estoy trabajando en|voy a (?:hacerme cargo|trabajar en)|asígnamelo)"
    r"|\b(?:je (?:m['’]en occupe|travaille sur|vais (?:m['’]en occuper|travailler sur)))"
    r"|\b(?:ich (?:arbeite (?:daran|an)|übernehme)|vou (?:assumir|trabalhar)|estou trabalhando)"
    r"|我(?:来处理|来修复|正在处理|正在修复)|(?:対応|修正)します",
    re.I,
)


def claims_issue(event):
    actor = event.get("actor") or event.get("user") or {}
    if actor.get("type") == "Bot" or actor.get("login", "").casefold().endswith("[bot]"):
        return False
    content = re.sub(
        r"(?ms)^[ \t]*(?:\x60{3,}|~{3,}).*?^[ \t]*(?:\x60{3,}|~{3,})[^\n]*",
        "",
        event.get("body") or "",
    )
    content = re.sub(r"(?m)^[ \t]*>[^\n]*|\x60[^\x60\n]*\x60", "", content)
    return bool(CLAIM.search(content))


class Scores(BaseModel):
    approachability: int = Field(ge=0, le=25)
    reproducibility: int = Field(ge=0, le=25)
    demand: int = Field(ge=0, le=25)
    testability: int = Field(ge=0, le=25)

    @property
    def total(self):
        return sum(self.model_dump().values())


class Pull(BaseModel):
    number: int = Field(gt=0)
    state: Literal["open", "closed", "merged", "unknown"]


class ProblemSignals(BaseModel):
    kind: Literal["bug", "enhancement", "documentation", "unspecified"]
    reproduction_steps_mentioned: bool
    code_example_found: bool
    expected_behavior_mentioned: bool
    actual_behavior_mentioned: bool


def problem_signals(body, labels):
    kind = next(
        (name for name in ("bug", "enhancement", "documentation") if name in labels), "unspecified"
    )
    return ProblemSignals(
        kind=kind,
        reproduction_steps_mentioned=bool(
            re.search(
                r"\b(?:steps to reproduce|minimal repro(?:duction)?|reproducer)\b", body, re.I
            )
        ),
        code_example_found=bool(re.search(r"\x60{3}[^\n]*\n\s*[^\s\x60][\s\S]*?\x60{3}", body)),
        expected_behavior_mentioned=bool(
            re.search(r"\bexpected (?:behavio[u]?r|result|output)", body, re.I)
        ),
        actual_behavior_mentioned=bool(
            re.search(r"\bactual (?:behavio[u]?r|result|output)", body, re.I)
        ),
    )


class Issue(BaseModel):
    repo: str
    number: int = Field(gt=0)
    title: str
    state: Literal["open", "closed", "unavailable"]
    labels: list[str]
    assignees: list[str]
    comments: int
    last_comment: datetime | None
    claim_signal: bool
    linked_pulls: list[Pull]
    unresolved_link: bool
    availability_revision: str | None = None  # Older caches remain readable.
    updated: datetime
    checked: datetime
    rules: Rules
    problem: ProblemSignals
    scores: Scores

    @property
    def key(self):
        return f"{self.repo}#{self.number}"

    @property
    def availability(self):
        if self.state != "open":
            return self.state
        if self.assignees or any(p.state in {"open", "merged"} for p in self.linked_pulls):
            return "occupied"
        if (
            self.claim_signal
            or self.unresolved_link
            or any(p.state == "unknown" for p in self.linked_pulls)
        ):
            return "check discussion"
        return "no conflict found"


def score(raw, labels, rules, problem):
    approachable = bool(labels & {"good first issue", "easy", "beginner", "starter"})
    complex_work = bool(labels & {"complex", "hard", "epic"})
    reactions = (raw.get("reactions") or {}).get("+1", 0)
    return Scores(
        approachability=0 if complex_work else 25 if approachable else 10,
        reproducibility=15 * problem.reproduction_steps_mentioned + 10 * problem.code_example_found,
        demand=min(25, 3 * reactions + min(10, raw["comments"]) + 8 * ("help wanted" in labels)),
        testability=15 * rules.test_directory + 10 * rules.requires_tests,
    )


def observe(api, repo, raw, rules, checked):
    if "pull_request" in raw:
        raise DiscoveryError("Select an issue rather than a pull request.")
    labels = [item["name"] for item in raw["labels"]]
    normalized = {label.casefold() for label in labels}
    pulls = {}
    claim = bool(normalized & CLAIM_LABELS)
    unresolved = False
    last_comment = None
    revision = sha256()

    def note(*values):
        # Hash only the public issue and its observed activity; never retain comment text.
        revision.update(json.dumps(values, separators=(",", ":")).encode() + b"\n")

    note(
        repo,
        raw["number"],
        raw["state"],
        raw["updated_at"],
        raw.get("title"),
        raw.get("body"),
        sorted(normalized),
        sorted(a["login"] for a in raw["assignees"]),
        raw["comments"],
    )
    for event in api.pages(f"/repos/{repo}/issues/{raw['number']}/timeline"):
        if event["event"] == "commented":
            timestamp = datetime.fromisoformat(event["created_at"])
            last_comment = max(last_comment or timestamp, timestamp)
            actor = event.get("actor") or event.get("user") or {}
            note(
                "comment",
                event.get("id"),
                event["created_at"],
                event.get("updated_at"),
                actor.get("login"),
                actor.get("type"),
                event.get("body"),
            )
            claim |= claims_issue(event)
        if event["event"] == "connected":
            note("connected", event.get("id"), event.get("created_at"))
            unresolved = True
        if event["event"] != "cross-referenced":
            continue
        source = (event.get("source") or {}).get("issue") or {}
        if "pull_request" not in source:
            continue
        # Never import identifiers, titles or bodies from another (possibly private) repository.
        if (source.get("repository_url") or "").lower() != f"https://api.github.com/repos/{repo}":
            note("external-reference", event.get("id"), event.get("created_at"))
            unresolved = True
            continue
        number = int(source["number"])
        details = source["pull_request"] or {}
        if source.get("state") == "closed" and "merged_at" not in details:
            details = api.get(f"/repos/{repo}/pulls/{number}").json()
        state = "merged" if details.get("merged_at") else source.get("state")
        pull = Pull(number=number, state=state or "unknown")
        note("pull", number, pull.state)
        pulls[pull.number] = pull
    problem = problem_signals(raw.get("body") or "", normalized)
    return Issue(
        repo=repo,
        number=raw["number"],
        title=raw["title"],
        state=raw["state"],
        labels=labels,
        assignees=[a["login"] for a in raw["assignees"]],
        comments=raw["comments"],
        last_comment=last_comment,
        claim_signal=claim,
        linked_pulls=sorted(pulls.values(), key=lambda p: p.number),
        unresolved_link=unresolved,
        availability_revision=revision.hexdigest(),
        updated=raw["updated_at"],
        checked=checked,
        rules=rules,
        problem=problem,
        scores=score(raw, normalized, rules, problem),
    )
