"""The short answer for a person: what was found, how sure it is and what to open.

Every line comes from a field of the full record. A missing signal is worded as
"not found", never as permission. Our own words are ASCII, so that old Windows
consoles and pipes can show them.
"""

import textwrap
from datetime import UTC, datetime
from itertools import groupby
from urllib.parse import quote

from .ai_policy import allows_ai, refuses_ai
from .analysis import CLAIM_LABELS, Issue
from .policies import MAX_QUOTE_LENGTH
from .storage import is_stale

MAX_QUOTES = 3
MAX_UNREAD = 3


def safe_text(value):
    """Third-party text without terminal controls or line breaks."""
    return "".join(c if c.isprintable() else " " for c in value)


def short_answer(issue: Issue, *, width: int = 80, now: datetime | None = None) -> str:
    def wrap(text, first="", rest=None):
        return textwrap.fill(
            safe_text(text),
            max(width, 40),
            initial_indent=first,
            subsequent_indent=" " * len(first) if rest is None else rest,
            break_long_words=False,  # Links and file names stay in one piece.
            break_on_hyphens=False,
        )

    def block(heading, lines=()):
        return "\n".join([wrap(heading), *(wrap(line, "  - ") for line in lines)])

    blocks = [wrap(f"{issue.key}: {issue.title}"), block(*_availability(issue))]
    if issue.rules.participation_signal == "prohibited":
        blocks.append(wrap("Outside pull requests: the contribution guide refuses them."))
    elif issue.rules.participation_signal == "review":
        blocks.append(wrap("Outside pull requests: the rules mention them, so read that part."))

    ai = [wrap(_ai_rules(issue.rules))]
    shown = issue.rules.ai_quotes[:MAX_QUOTES]
    for source, quotes in groupby(shown, key=lambda q: q.source):
        ai.append(wrap(f"From {source.removeprefix('https://github.com/')}:", "  "))
        for item in quotes:
            cut = " ..." if len(item.text) >= MAX_QUOTE_LENGTH else ""
            ai.append(wrap(f'"{item.text}{cut}"', "  - "))
    if more := len(issue.rules.ai_quotes) - len(shown):
        ai.append(f"  {more} more in the full record.")
    blocks.append("\n".join(ai))

    mentioned = [
        name
        for name, found in (
            ("tests", issue.rules.requires_tests),
            ("a contributor agreement (CLA)", issue.rules.cla_mentioned),
            ("a sign-off (DCO)", issue.rules.signoff_mentioned),
        )
        if found
    ]
    if mentioned:
        blocks.append(wrap(f"The rules also mention: {', '.join(mentioned)}."))
    blocks.append("\n".join(["Open before you start:", *(f"  {x}" for x in _to_open(issue))]))

    checked = f"Checked {issue.checked.astimezone(UTC):%Y-%m-%d %H:%M} UTC."
    if is_stale(issue, now or datetime.now(UTC)):
        checked += " That is over a week ago: run analyze again."
    blocks.append(f"{checked}\nFull record: oss inspect '{safe_text(issue.key)}' --json")
    return "\n\n".join(blocks)


def _availability(issue):
    """A heading and the evidence for it."""
    reasons = _evidence(issue)
    match issue.availability:
        case "closed":
            return "Is it free? The issue is closed.", reasons
        case "unavailable":
            return "Is it free? The issue was moved, deleted or hidden.", []
        case "occupied":
            return "Is it free? Probably not:", reasons
        case "check discussion":
            return "Is it free? Unclear. Look at this first:", reasons
    return (
        "Is it free? No sign that it is taken, which is not permission. No assignee, open "
        "pull request or comment that sounds like a claim was found.",
        reasons,
    )


def _evidence(issue):
    others = len(issue.assignees) - issue.assigned_to_me
    if issue.assigned_to_me:
        yield f"It is assigned to you{f' and {others} more' if others else ''}."
    elif others:
        yield f"It is assigned to {', '.join(issue.assignees)}."
    for pull in issue.linked_pulls:
        yield {
            "open": f"Open pull request #{pull.number} is linked.",
            "merged": f"Pull request #{pull.number} is linked and merged, but the issue is still "
            "open. It may have fixed only a part.",
            "closed": f"Pull request #{pull.number} is linked and was closed without merging.",
            "unknown": f"Pull request #{pull.number} is linked, its state is unknown.",
        }[pull.state]
    labels = [label for label in issue.labels if label.casefold() in CLAIM_LABELS]
    if labels:
        yield f"It has the label {', '.join(labels)}."
    if issue.issue_author_pr_offer:
        yield "The author offered to open a pull request."
    if issue.comment_work_intent:
        yield "A commenter would like to work on it."
    if issue.claim_signal and not (
        labels or issue.issue_author_pr_offer or issue.comment_work_intent
    ):
        yield "A comment sounds like someone is taking it."
    for who, found in (
        ("The author", issue.issue_author_branch_reference),
        ("A commenter", issue.comment_author_branch_reference),
    ):
        if found:
            yield (
                f"{who} linked to code in their own repository of the same name. "
                "It may be a started fix."
            )
    if issue.unresolved_link:
        yield "The timeline has a link that was not followed, such as one to another repository."
    if issue.timeline_incomplete:
        yield "Some comments could not be read."


def _ai_rules(rules):
    if rules.files_error:
        return (
            f"AI rules: not known. The project's files could not be read ({rules.files_error}), so "
            "there may be a ban on AI or on outside pull requests. Run analyze again, or look in "
            "the repository yourself."
        )
    if not rules.document_digests:
        return "AI rules: not known. No contribution guide, README or policy file was read."
    if rules.ai == "prohibited":
        return "AI rules: a ban on AI-made contributions was found."
    if rules.ai == "permitted":
        return "AI rules: a one-line policy allows AI use."
    if rules.ai == "unknown":
        return "AI rules: none found in the files that were read, which is not permission."
    shown = [quote.text for quote in rules.ai_quotes[:MAX_QUOTES]]
    if any(map(allows_ai, shown)):
        return "AI rules: the project says it accepts AI use, with conditions. Read them."
    if any(map(refuses_ai, shown)):
        return "AI rules: some AI use is refused, and it may be all of it. Read these first."
    if rules.ai_quotes:
        return "AI rules: read them. No full ban was recognized, but one can be missed."
    if rules.ai_sources:
        return "AI rules: AI is mentioned, but no rule was recognized. Read the files below."
    if rules.read_errors or rules.unread_files or rules.unchecked_links:
        return (
            "AI rules: not known for sure. Some files or links could not be read, and the "
            "rest does not mention AI. Look at those marked below."
        )
    return "AI rules: none found in the files that were read, which is not permission."


def _to_open(issue):
    """Links to the originals: the issue, open pull requests, the rules, what was not read."""
    root = f"https://github.com/{issue.repo}"
    rules = issue.rules
    last = f", last on {issue.last_comment:%Y-%m-%d}" if issue.last_comment else ""
    count = f"{issue.comments} comment{'s' * (issue.comments != 1)}"
    yield f"{root}/issues/{issue.number} ({count}{last})"
    for pull in issue.linked_pulls:
        if pull.state == "open":
            yield f"{root}/pull/{pull.number}"

    def link(path):
        # HEAD is the default branch, whatever its name.
        return safe_text(path if "://" in path else f"{root}/blob/HEAD/{quote(path)}")

    sources = [item.source for item in rules.ai_quotes[:MAX_QUOTES]] or rules.ai_sources
    if rules.participation_signal != "unknown":
        sources = [*sources, *rules.participation_sources]
    if rules.contribution_guide:
        sources = [*sources, rules.contribution_guide]
    # A file found both in the repository and through a link is one document.
    unread = [*rules.unread_files, *rules.unchecked_links]
    # What failed to load comes first: another run may read it.
    unread = list(dict.fromkeys([*rules.read_errors, *unread]))
    if not rules.document_digests:
        yield f"{root} (its files were not read by oss)"
    documents = {rules.document_digests.get(path, path): path for path in reversed(sources)}
    for path in reversed(documents.values()):
        if path not in unread:
            yield link(path)
    for path in unread[:MAX_UNREAD]:
        reason = rules.read_errors.get(path)
        yield f"{link(path)} (not read by oss{f': {reason}' if reason else ''})"
    if more := len(unread) - MAX_UNREAD:
        if more > 0:
            yield f"{more} more unread, listed in the full record"
