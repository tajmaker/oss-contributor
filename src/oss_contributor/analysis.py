import base64
import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from .github import DiscoveryError

PolicyState = Literal["unknown", "review", "permitted", "prohibited"]
POLICY_FILE = re.compile(
    r"(contributing|agents|readme|governance|(?:generative[-_])?ai(?:[-_](?:policy|usage|guidelines))?|"
    r"ai[-_]assisted[-_]contributions?|(?:generative[-_])?ai[-_]contributions?|"
    r"llm[-_](?:policy|guidelines)|license|licence|copying)(?:\.(?:md|rst|txt))?",
    re.I,
)
AI = re.compile(
    r"\b(ai|llms?|copilot|chatgpt|claude|codex|artificial intelligence|generative models?)\b", re.I
)
PERMIT = re.compile(
    r"(?:#+[ \t]+(?:AI policy|AI guidelines)[ \t]*\n\s*)?"
    r"(?:AI[- ]assisted contributions|AI tools) are (?:allowed|permitted|welcome)[.!]?",
    re.I,
)
DENY = re.compile(
    r"^\s*(?:[-*]\s+)?(?:"
    r"(?:no|(?:we )?do not (?:use|accept))\s+(?:generative\s+)?(?:ai|llms?|copilot)"
    r"(?:[- ](?:assisted|generated))?(?: (?:tools?|code|contributions?|pull requests?))?|"
    r"(?:generative )?(?:ai|llm)(?:[- ](?:assisted|generated))?"
    r"(?: (?:usage|use|tools?|code|contributions?|pull requests?))? (?:is|are) "
    r"(?:prohibited|forbidden|banned|not (?:permitted|allowed|accepted)))\s*[.!]?\s*$",
    re.I | re.M,
)


class Rules(BaseModel):
    license: str
    files: list[str]
    ai: PolicyState
    ai_sources: list[str]
    test_directory: bool
    requires_tests: bool
    unread_files: list[str]
    signoff_mentioned: bool
    cla_mentioned: bool


def read_rules(api, repo, metadata):
    root = f"/repos/{repo}/contents"
    entries = api.get(root).json()
    directories = {e["name"] for e in entries if e["type"] == "dir"}
    files = [(e, "") for e in entries]
    for dirname in sorted(directories & {"docs", ".github"}):
        files.extend((e, dirname + "/") for e in api.get(f"{root}/{dirname}").json())
    paths, sources, unread = [], [], []
    ai: PolicyState = "unknown"
    unqualified_permission = False
    ambiguous = False
    requires_tests = False
    signoff = cla = False
    for entry, prefix in files:
        if entry["type"] != "file" or not POLICY_FILE.fullmatch(entry["name"]):
            continue
        path = prefix + entry["name"]
        paths.append(path)
        if entry.get("size", 0) > 500_000:
            unread.append(path)
            continue
        document = api.get(f"{root}/{path}").json()
        if document.get("encoding") != "base64":
            unread.append(path)
            continue
        content = base64.b64decode(document["content"]).decode("utf-8", errors="replace")
        if AI.search(content) or AI.search(path):
            sources.append(path)
            if DENY.search(content):
                ai = "prohibited"
            else:
                if entry["name"].lower().startswith(
                    ("ai-", "ai_", "generative-ai")
                ) and PERMIT.fullmatch(content.strip()):
                    unqualified_permission = True
                else:
                    ambiguous = True
        requires_tests |= bool(
            re.search(
                r"(?:must|should|required|include|add|write|run).{0,45}\btests?\b", content, re.I
            )
        )
        signoff |= bool(
            re.search(r"\b(?:developer certificate of origin|dco|signed-off-by)\b", content, re.I)
        )
        cla |= bool(re.search(r"\b(?:contributor license agreement|cla)\b", content, re.I))
    if sources and ai != "prohibited":
        ai = "permitted" if unqualified_permission and not ambiguous and not unread else "review"
    return Rules(
        license=(metadata.get("license") or {}).get("spdx_id") or "unknown",
        files=sorted(paths),
        ai=ai,
        ai_sources=sorted(sources),
        unread_files=sorted(unread),
        test_directory=bool(directories & {"tests", "test", "__tests__", "testing"}),
        requires_tests=requires_tests,
        signoff_mentioned=signoff,
        cla_mentioned=cla,
    )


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
    state: Literal["open", "closed"]
    labels: list[str]
    assignees: list[str]
    comments: int
    last_comment: datetime | None
    claim_signal: bool
    linked_pulls: list[Pull]
    unresolved_link: bool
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
        if self.state == "closed":
            return "closed"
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
    pulls = {}
    claim = unresolved = False
    last_comment = None
    for event in api.pages(f"/repos/{repo}/issues/{raw['number']}/timeline"):
        if event["event"] == "commented":
            timestamp = datetime.fromisoformat(event["created_at"])
            last_comment = max(last_comment or timestamp, timestamp)
            claim |= bool(
                re.search(
                    r"\b(?:i(?:'m| am) working on|i(?:'ll| will) (?:take|work on)|"
                    r"working on (?:this|it)|assign (?:this to )?me)\b",
                    event.get("body") or "",
                    re.I,
                )
            )
        if event["event"] == "connected":
            unresolved = True
        if event["event"] != "cross-referenced":
            continue
        source = (event.get("source") or {}).get("issue") or {}
        if "pull_request" not in source:
            continue
        # Never import identifiers, titles or bodies from another (possibly private) repository.
        if (source.get("repository_url") or "").lower() != f"https://api.github.com/repos/{repo}":
            unresolved = True
            continue
        number = int(source["number"])
        details = source["pull_request"] or {}
        if source.get("state") == "closed" and "merged_at" not in details:
            details = api.get(f"/repos/{repo}/pulls/{number}").json()
        state = "merged" if details.get("merged_at") else source.get("state")
        pull = Pull(number=number, state=state or "unknown")
        pulls[pull.number] = pull
    normalized = {v.casefold() for v in labels}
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
        updated=raw["updated_at"],
        checked=checked,
        rules=rules,
        problem=problem,
        scores=score(raw, normalized, rules, problem),
    )
