import json
import re
from datetime import datetime
from hashlib import sha256
from typing import Literal, get_args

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


def claims_issue(body, actor):
    if actor.get("type") == "Bot" or actor.get("login", "").casefold().endswith("[bot]"):
        return False
    content = re.sub(
        r"(?ms)^[ \t]*(?:\x60{3,}|~{3,}).*?^[ \t]*(?:\x60{3,}|~{3,})[^\n]*",
        "",
        body,
    )
    content = re.sub(r"(?m)^[ \t]*>[^\n]*|\x60[^\x60\n]*\x60", "", content)
    return bool(CLAIM.search(content))


ISSUE_AUTHOR_PR_OFFER = re.compile(
    r"^(?:"
    r"(?:i(?:['’]m| am) )?happy to|"
    r"i(?:['’]d| would) be happy to|"
    r"i(?:['’]ll| will| can| could| would like to)"
    r") (?:open|submit|create|send) (?:a|an|the) (?:pr|pull request)\b",
    re.I,
)

ISSUE_OFFER_AMBIGUOUS = re.compile(
    r"\?|\[(?:yes\s*/\s*no|no\s*/\s*yes|y\s*/\s*n|n\s*/\s*y)\]"
    r"|\bi(?: (?:will|can|could|would) not| (?:won|can|couldn|wouldn)['’]t|"
    r" cannot|(?:['’]ll|['’]d) not)\b",
    re.I,
)
_RAW_OFFER_TAGS = "pre|code|blockquote|template|textarea|script|style"
_RAW_OFFER_TOKEN = re.compile(
    rf"(?is)<!--.*?(?:-->|$)|</(?P<close>{_RAW_OFFER_TAGS})\s*>"
    rf"|<(?P<open>{_RAW_OFFER_TAGS})(?=[\s/>]|$)"
)
_RAW_OFFER_ATTRIBUTES = re.compile(r"""(?:[^<>"']|"[^"]*"|'[^']*')*>""")


def _mask_raw_offer_text(body):
    """Blank selected hidden/code/quote blocks, including nested raw HTML.

    An ambiguous opener or mismatched closer causes the rest of a raw block to
    be ignored. This is a bounded token scan, not a general Markdown parser.
    """

    def blank(text):
        return re.sub(r"[^\r\n]", " ", text)

    parts = []
    stack = []
    cursor = position = 0
    while token := _RAW_OFFER_TOKEN.search(body, position):
        position = token.end()
        if token[0].startswith("<!--"):
            if not stack:
                parts.extend((body[cursor : token.start()], blank(token[0])))
                cursor = position
            continue
        if opener := token["open"]:
            if not stack:
                parts.append(body[cursor : token.start()])
                cursor = token.start()
            stack.append(opener.casefold())
            attributes = _RAW_OFFER_ATTRIBUTES.match(body, position)
            if attributes is None:
                break
            position = attributes.end()
        elif stack:
            if token["close"].casefold() != stack[-1]:
                break
            stack.pop()
            if not stack:
                parts.append(blank(body[cursor:position]))
                cursor = position
    parts.append(blank(body[cursor:]) if stack else body[cursor:])
    return "".join(parts)


def _non_bot_user(author):
    if not isinstance(author, dict) or author.get("type") != "User":
        return False
    login = author.get("login")
    return isinstance(login, str) and bool(login.strip()) and not login.casefold().endswith("[bot]")


def _visible_paragraph_starts(body, *, standalone=False):
    # Remove hidden text and raw code/quotations without manufacturing a new line.
    body = _mask_raw_offer_text(body)
    fence = None
    paragraph_start = True
    lines = body.splitlines()
    for index, line in enumerate(lines):
        if fence:
            closing = re.fullmatch(r" {0,3}(`{3,}|~{3,})[ \t]*", line)
            if closing and closing[1].startswith(fence):
                fence = None
            continue
        opening = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if opening:
            fence = opening[1]
            paragraph_start = False
            continue
        if not line.strip():
            paragraph_start = True
            continue
        # Only an unindented paragraph's first line. This also excludes Markdown
        # list/quote continuations, indented examples, and checkbox templates.
        if paragraph_start and (
            not standalone or index + 1 == len(lines) or not lines[index + 1].strip()
        ):
            yield line
        paragraph_start = False


def issue_author_offers_pr(body, author):
    """Notice a narrow issue-body offer from a non-bot account, not an assignment."""
    return _non_bot_user(author) and any(
        ISSUE_AUTHOR_PR_OFFER.match(line) and not ISSUE_OFFER_AMBIGUOUS.search(line)
        for line in _visible_paragraph_starts(body)
    )


COMMENT_WORK_INTENT = re.compile(
    r"i(?:['’]d| would) like to (?:work on|take|fix) "
    r"(?:this(?: (?:one|issue|bug))?|it)\.?[ \t]*",
    re.I,
)


def comment_offers_work(body, author):
    """Notice a standalone prospective work statement, not an assignment.

    Keep the new signal narrower than the legacy claim matcher; do not infer
    intent from quoted text, a question or a statement with qualifiers.
    """
    return _non_bot_user(author) and any(
        COMMENT_WORK_INTENT.fullmatch(line)
        for line in _visible_paragraph_starts(body, standalone=True)
    )


_AUTHOR_TREE_URL = re.compile(
    r"(?i:https://github\.com)/([a-zA-Z0-9-]+)/([a-zA-Z0-9_.-]+)/tree/"
    r"([a-zA-Z0-9_-][a-zA-Z0-9._/-]*)",
    re.ASCII,
)


def author_references_tree(body, author, repo):
    """Notice a visible URL matching the posting account, not a verified fork.

    Deliberately support only bare whitespace-delimited URLs on the first line
    of an unindented prose paragraph. Never follow or retain the URL.
    """
    if not _non_bot_user(author) or len(body) > 65536:
        return False
    owner, name = repo.casefold().split("/", 1)
    login = author["login"].casefold()
    if owner == login:
        return False
    # Unknown HTML structure may hide arbitrary text starting on that line.
    # Consider only preceding complete lines, so later unrelated markup cannot
    # suppress an already-visible cue.
    visible = _mask_raw_offer_text(body)
    lines = visible.splitlines(keepends=True)
    for index, line in enumerate(lines):
        if re.search(r"<[!/a-zA-Z]", line):
            visible = "".join(lines[:index])
            break
    for line in _visible_paragraph_starts(visible):
        if not line or not line[0].isalnum() or any(c in line for c in "`[]<>"):
            continue
        for token in line.split():
            match = _AUTHOR_TREE_URL.fullmatch(token)
            if not match:
                continue
            account, repository, ref = match.groups()
            if account.casefold() != login or repository.casefold() != name:
                continue
            # Ref and optional subpath are opaque; reject ambiguous or malformed
            # components instead of interpreting or normalizing their meaning.
            if ".." in ref or any(
                not part or part.startswith(".") or part.endswith((".", ".lock"))
                for part in ref.split("/")
            ):
                continue
            return True
    return False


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


def has_to_reproduce_section(body):
    """Recognize the named Markdown section, not proof that its steps work."""
    if "to reproduce" not in body.casefold():
        return False
    # Blank comments and raw code examples without manufacturing headings.
    body = re.sub(
        r"(?is)<!--.*?(?:-->|$)|<(pre|code)\b[^<>]*>.*?(?:</\1\s*>|$)",
        lambda match: re.sub(r"[^\r\n]", " ", match[0]),
        body,
    )
    section = False
    fence = None
    fence_example = False
    quoted = False
    for line in body.splitlines():
        if fence:
            closing = re.fullmatch(r" {0,3}(`{3,}|~{3,})[ \t]*", line)
            if closing and closing[1].startswith(fence):
                fence = None
                continue
            if fence_example:
                continue
        else:
            if re.match(r"^[ \t]*>", line):
                quoted = True
                continue
            heading = re.match(r"^ {0,3}#{1,6}[ \t]+(.*)$", line)
            if heading:
                quoted = False
                section = bool(
                    re.fullmatch(r"to reproduce[ \t]*:?(?:[ \t]+#+)?[ \t]*", heading[1], re.I)
                )
                continue
            # An unmarked paragraph continuing a quote is not a local instruction.
            if quoted:
                if line.strip():
                    continue
                quoted = False
            opening = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
            if opening:
                fence = opening[1]
                language = opening[2].strip().casefold().split(maxsplit=1)
                # Explicit code fences can be reproduction evidence, but Markdown
                # templates and ambiguous unlabeled examples are not new steps.
                fence_example = not language or language[0] in {"md", "markdown", "mdx"}
                continue
        if section:
            content = re.sub(r"^(?:[-*+]|\d+[.)])(?:\s+|$)", "", line.strip())
            content = re.sub(r"^\[[ xX]\](?:\s+|$)", "", content)
            if re.fullmatch(r"(?:\s*</?[a-zA-Z][^<>]*>)+\s*", content):
                continue
            content = content.strip(" *_`.:;!?").casefold()
            if any(char.isalnum() for char in content) and content not in {
                "n/a",
                "na",
                "none",
                "not applicable",
                "no response",
                "todo",
                "tbd",
            }:
                return True
    return False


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
            or has_to_reproduce_section(body)
        ),
        code_example_found=bool(re.search(r"\x60{3}[^\n]*\n\s*[^\s\x60][\s\S]*?\x60{3}", body)),
        expected_behavior_mentioned=bool(
            re.search(r"\bexpected (?:behavio[u]?r|result|output)", body, re.I)
        ),
        actual_behavior_mentioned=bool(
            re.search(r"\bactual (?:behavio[u]?r|result|output)", body, re.I)
        ),
    )


Association = Literal[
    "OWNER",
    "MEMBER",
    "COLLABORATOR",
    "CONTRIBUTOR",
    "FIRST_TIMER",
    "FIRST_TIME_CONTRIBUTOR",
    "MANNEQUIN",
    "NONE",
    "UNKNOWN",
]


class CommentSource(BaseModel):
    """Public source metadata for a human reader, not proof of project authority."""

    id: int = Field(gt=0)
    association: Association = "UNKNOWN"
    is_bot: bool | None = None


class Issue(BaseModel):
    repo: str
    number: int = Field(gt=0)
    title: str
    state: Literal["open", "closed", "unavailable"]
    labels: list[str]
    github_id: int | None = Field(default=None, gt=0)
    comment_sources: list[CommentSource] = Field(default_factory=list)
    assignees: list[str]
    assigned_to_me: bool = False  # Compared with --login when observed.
    comments: int
    last_comment: datetime | None
    claim_signal: bool
    issue_author_pr_offer: bool = False  # Older observations have no such evidence.
    comment_work_intent: bool = False
    issue_author_branch_reference: bool = False
    comment_author_branch_reference: bool = False
    linked_pulls: list[Pull]
    unresolved_link: bool
    timeline_incomplete: bool = False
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
        if (self.assignees and not self.assigned_to_me) or any(
            p.state == "open" for p in self.linked_pulls
        ):
            return "occupied"
        # A merged PR may have fixed only a part or merely mentioned the issue,
        # which is still open. Sharing an assignment also needs a conversation.
        if (
            len(self.assignees) > 1
            or any(p.state == "merged" for p in self.linked_pulls)
            or self.claim_signal
            or self.issue_author_branch_reference
            or self.comment_author_branch_reference
            or self.unresolved_link
            or self.timeline_incomplete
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


def is_count(value, minimum=0):
    return type(value) is int and minimum <= value < 2**63


def matching_identity(record, key, expected):
    value = record.get(key, expected)
    return isinstance(value, str) and value.lower() == expected.lower()


def evidence_time(value, message):
    if isinstance(value, str):
        try:
            stamp = datetime.fromisoformat(value)
        except ValueError:
            pass
        else:
            if stamp.tzinfo is not None:
                return stamp
    raise DiscoveryError(message)


def named_records(value, key):
    return isinstance(value, list) and all(
        isinstance(item, dict) and isinstance(item.get(key), str) and bool(item[key].strip())
        for item in value
    )


def validate_issue(raw, repo, *, number=None, open_only=False):
    message = f"Invalid GitHub issue evidence for {repo}."
    if not isinstance(raw, dict):
        raise DiscoveryError(message)
    if "pull_request" in raw:
        raise DiscoveryError("Select an issue rather than a pull request.")
    issue_number = raw.get("number")
    state = raw.get("state")
    body = raw.get("body")
    repo_url = f"https://api.github.com/repos/{repo}"
    if (
        not is_count(issue_number, 1)
        or ("id" in raw and not is_count(raw["id"], 1))
        or (number is not None and issue_number != number)
        or not matching_identity(raw, "repository_url", repo_url)
        or not matching_identity(raw, "url", f"{repo_url}/issues/{issue_number}")
        or state not in ("open", "closed")
        or (open_only and state != "open")
        or not isinstance(raw.get("title"), str)
        or (body is not None and not isinstance(body, str))
        or not named_records(raw.get("labels"), "name")
        or any("id" in label and not is_count(label["id"], 1) for label in raw["labels"])
        or not named_records(raw.get("assignees"), "login")
        or not is_count(raw.get("comments"))
    ):
        raise DiscoveryError(message)
    reactions = raw.get("reactions")
    if reactions is not None and (
        not isinstance(reactions, dict) or not is_count(reactions.get("+1", 0))
    ):
        raise DiscoveryError(message)
    evidence_time(raw.get("updated_at"), message)
    return raw


def optional_object(record, key, message):
    value = record.get(key)
    if value is not None and not isinstance(value, dict):
        raise DiscoveryError(message)
    return value or {}


def public_comment_source(event, repo, number, author, message):
    """Only link comments observed on this public issue, never nested reference payloads."""
    root = f"https://api.github.com/repos/{repo}/issues"
    if not matching_identity(event, "issue_url", f"{root}/{number}"):
        raise DiscoveryError(message)
    comment_id = event.get("id")
    if comment_id is None:
        return None  # May count as activity, but cannot be cited as a specific comment.
    if (
        not is_count(comment_id, 1)
        or not matching_identity(event, "url", f"{root}/comments/{comment_id}")
        or not matching_identity(
            event,
            "html_url",
            f"https://github.com/{repo}/issues/{number}#issuecomment-{comment_id}",
        )
    ):
        raise DiscoveryError(message)
    role = event.get("author_association")
    bot = None
    if author.get("type") == "Bot" or author.get("login", "").casefold().endswith("[bot]"):
        bot = True
    elif author.get("type") == "User" and author.get("login"):
        bot = False
    return CommentSource(
        id=comment_id,
        association=role if role in get_args(Association) else "UNKNOWN",
        is_bot=bot,
    )


def observe(api, repo, raw, rules, checked, login=None):
    labels = [item["name"] for item in raw["labels"]]
    normalized = {label.casefold() for label in labels}
    pulls = {}
    author_offer = issue_author_offers_pr(raw.get("body") or "", raw.get("user"))
    claim = bool(normalized & CLAIM_LABELS) or author_offer
    comment_intent = False
    author_branch = author_references_tree(raw.get("body") or "", raw.get("user"), repo)
    comment_branch = False
    unresolved = False
    last_comment = None
    observed_comments = 0
    comment_sources = {}
    revision = sha256()

    def note(*values):
        # Hash only the public issue and its observed activity; never retain comment text.
        revision.update(json.dumps(values, separators=(",", ":")).encode() + b"\n")

    note(
        repo,
        raw["number"],
        raw.get("id"),
        raw["state"],
        raw["updated_at"],
        raw.get("title"),
        raw.get("body"),
        sorted((label["name"], label.get("id", 0)) for label in raw["labels"]),
        sorted(a["login"] for a in raw["assignees"]),
        raw["comments"],
    )
    if author_offer:
        # Newly detected evidence invalidates old worksheets for affected issues.
        note("issue-author-pr-offer", True)
    if author_branch:
        note("issue-author-tree-reference-v1", raw["user"]["login"], raw["user"]["type"])
    message = f"Invalid GitHub timeline evidence for {repo}#{raw['number']}."
    for event in api.pages(f"/repos/{repo}/issues/{raw['number']}/timeline"):
        kind = event.get("event")
        if not isinstance(kind, str) or not kind:
            raise DiscoveryError(message)
        if kind == "commented":
            observed_comments += 1
            timestamp = evidence_time(event.get("created_at"), message)
            if event.get("updated_at") is not None:
                evidence_time(event["updated_at"], message)
            last_comment = max(last_comment or timestamp, timestamp)
            actors = [optional_object(event, name, message) for name in ("actor", "user")]
            if any(
                field in actor and not isinstance(actor[field], str)
                for actor in actors
                for field in ("login", "type")
            ) or not isinstance(event.get("body"), str):
                raise DiscoveryError(message)
            actor = actors[0] or actors[1]
            author = actors[1]  # The timeline actor need not be the original comment author.
            source_ref = public_comment_source(event, repo, raw["number"], author, message)
            if source_ref is not None:
                if source_ref.id in comment_sources:
                    raise DiscoveryError(message)
                comment_sources[source_ref.id] = source_ref
            note(
                "comment",
                event.get("id"),
                event["created_at"],
                event.get("updated_at"),
                actor.get("login"),
                actor.get("type"),
                author.get("login"),
                author.get("type"),
                event.get("author_association"),
                event.get("body"),
            )
            legacy_claim = claims_issue(event["body"], author or actor)
            claim |= legacy_claim
            if not legacy_claim and comment_offers_work(event["body"], author):
                comment_intent = claim = True
                # Same comment text now yields additional evidence: old reviews
                # must not survive the classification change.
                note("comment-explicit-work-intent-v1", event.get("id"))
            if author_references_tree(event["body"], author, repo):
                comment_branch = True
                note("comment-author-tree-reference-v1", event.get("id"))
        if kind == "connected":
            note("connected", event.get("id"), event.get("created_at"))
            unresolved = True
        if kind != "cross-referenced":
            continue
        source = optional_object(optional_object(event, "source", message), "issue", message)
        if not source:
            note("unresolved-reference", event.get("id"), event.get("created_at"))
            unresolved = True
        if "pull_request" not in source:
            continue
        # Never import identifiers, titles or bodies from another (possibly private) repository.
        reference_repo = source.get("repository_url")
        if reference_repo is not None and not isinstance(reference_repo, str):
            raise DiscoveryError(message)
        repo_url = f"https://api.github.com/repos/{repo}"
        if (reference_repo or "").lower() != repo_url:
            note("external-reference", event.get("id"), event.get("created_at"))
            unresolved = True
            continue
        number = source.get("number")
        state = source.get("state")
        details = source["pull_request"]
        if (
            not is_count(number, 1)
            or state not in ("open", "closed")
            or not isinstance(details, dict)
        ):
            raise DiscoveryError(message)
        if state == "closed" and "merged_at" not in details:
            details = api.get(f"/repos/{repo}/pulls/{number}").json()
            if (
                not isinstance(details, dict)
                or not is_count(details.get("number", number), 1)
                or details.get("number", number) != number
                or details.get("state", state) != state
                or not matching_identity(details, "url", f"{repo_url}/pulls/{number}")
                or "merged_at" not in details
            ):
                raise DiscoveryError(message)
        merged_at = details.get("merged_at")
        if merged_at is not None:
            evidence_time(merged_at, message)
            if state != "closed":
                raise DiscoveryError(message)
            state = "merged"
        pull = Pull(number=number, state=state)
        note("pull", number, pull.state)
        pulls[pull.number] = pull
    timeline_incomplete = observed_comments < raw["comments"]
    if timeline_incomplete:
        note("missing-comments", observed_comments)
    problem = problem_signals(raw.get("body") or "", normalized)
    assignees = [a["login"] for a in raw["assignees"]]
    me = (login or "").removeprefix("@").casefold()
    return Issue(
        repo=repo,
        number=raw["number"],
        title=raw["title"],
        state=raw["state"],
        labels=labels,
        github_id=raw.get("id"),
        comment_sources=[comment_sources[k] for k in sorted(comment_sources)],
        assignees=assignees,
        assigned_to_me=me in {a.casefold() for a in assignees},
        comments=raw["comments"],
        last_comment=last_comment,
        claim_signal=claim,
        issue_author_pr_offer=author_offer,
        comment_work_intent=comment_intent,
        issue_author_branch_reference=author_branch,
        comment_author_branch_reference=comment_branch,
        linked_pulls=sorted(pulls.values(), key=lambda p: p.number),
        unresolved_link=unresolved,
        timeline_incomplete=timeline_incomplete,
        availability_revision=revision.hexdigest(),
        updated=raw["updated_at"],
        checked=checked,
        rules=rules,
        problem=problem,
        scores=score(raw, normalized, rules, problem),
    )
