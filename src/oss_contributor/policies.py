import base64
import json
import re
from hashlib import sha256
from pathlib import PurePosixPath
from typing import Literal
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

from pydantic import BaseModel, Field

from .github import DiscoveryError, ScanLimit, repository

PolicyState = Literal["unknown", "review", "permitted", "prohibited"]
ParticipationSignal = Literal["unknown", "review", "prohibited"]
POLICY_EVALUATOR_VERSION = 3
MAX_POLICY_FILES = 24
MAX_POLICY_LINKS = 8
MAX_DOCUMENT_BYTES = 500_000
GUIDE_DIRS = (".github", ".", "docs")
DOCUMENT_ERRORS = (DiscoveryError, ValueError, KeyError, TypeError)
POLICY_FILE = re.compile(
    r"(contributing(?:[-_](?:guidelines|guide|policy))?|agents|readme|governance|"
    r"(?:generative[-_])?ai(?:[-_](?:policy|usage|guidelines|contributions?))?|"
    r"ai[-_]assisted[-_]contributions?|llm[-_](?:policy|guidelines)|license|licence|copying)"
    r"(?:\.(?:md|mdx|rst|txt|adoc))?",
    re.I,
)
AI = re.compile(
    r"\b(?:ai|llms?|copilot|chatgpt|claude|codex|artificial intelligence|"
    r"(?:generative|language) models?|ии|искусственн\w* интеллект\w*)\b",
    re.I,
)
PERMIT = re.compile(
    r"(?:AI[- ]assisted contributions|AI tools) are (?:allowed|permitted|welcome)[.!]?",
    re.I,
)
DENY = re.compile(
    r"(?:"
    r"(?:no|(?:we )?do not (?:use|accept))\s+(?:generative\s+)?(?:ai|llms?|copilot)"
    r"(?:[- ](?:assisted|generated))?(?: (?:tools?|code|contributions?|pull requests?))?|"
    r"(?:generative )?(?:ai|llm)(?:[- ](?:assisted|generated))?"
    r"(?: (?:usage|use|tools?|code|contributions?|pull requests?))? (?:is|are) "
    r"(?:prohibited|forbidden|banned|not (?:permitted|allowed|accepted)))[.!]?",
    re.I,
)
SCOPE_HEADING = re.compile(
    r"#{1,6}[ \t]+(?:AI (?:policy|guidelines)|contributing(?: guidelines)?)[ \t]*", re.I
)
AI_POINTER = re.compile(
    r"(?:(?:see|follow|read) (?:our |the )?)?"
    r"\[(?:AI (?:policy|guidelines)|LLM policy)\]\(<?[^<>\s)]+>?\)[.]?",
    re.I,
)
PARTICIPATION_CUE = re.compile(
    r"\b(?:external|outside|outsider)\b.{0,60}\b(?:patch(?:es)?|contribut\w*|pull requests?)\b"
    r"|\b(?:patch(?:es)?|contribut\w*|pull requests?)\b.{0,60}\b(?:external|outside|outsiders?)\b"
    r"|\b(?:only (?:current )?(?:maintainers|members)|(?:maintainers|members) only)\b",
    re.I,
)
PARTICIPATION_DENY = re.compile(
    r"(?:we do not accept (?:external|outside) (?:patches|contributions|pull requests)|"
    r"(?:external|outside) (?:patches|contributions|pull requests) "
    r"(?:are not accepted|are prohibited|will be closed)|"
    r"only (?:current )?maintainers may submit (?:patches|pull requests))[.!]?",
    re.I,
)
MAINTAINER_CHANGES = re.compile(r"only (?:current )?maintainers may submit changes[.!]?", re.I)
DECLARATIONS = (DENY, PERMIT, PARTICIPATION_DENY, MAINTAINER_CHANGES)
LINK = re.compile(r"\[([^\]\n]+)\]\(\s*<?([^<>\s)]+)>?", re.I)
HTTP_LINK = re.compile(r"https?://[^\s<>\])\x60]+", re.I)
POLICY_LINK = re.compile(
    r"(?:\b(?:ai|llm|generative|artificial.intelligence)\b.{0,35}"
    r"\b(?:polic(?:y|ies)|guidelines|rules|usage|use|contribut\w*)\b"
    r"|\b(?:contribut(?:ing|ion)[-_/ ](?:policy|guidelines|rules|guide)|contributing)\b)",
    re.I,
)


class Rules(BaseModel):
    license: str
    files: list[str]
    ai: PolicyState
    ai_sources: list[str]
    participation_signal: ParticipationSignal = "unknown"
    participation_sources: list[str] = Field(default_factory=list)
    test_directory: bool
    requires_tests: bool
    unread_files: list[str]
    signoff_mentioned: bool
    cla_mentioned: bool
    policy_links: list[str] = Field(default_factory=list)
    unchecked_links: list[str] = Field(default_factory=list)
    coverage_limited: bool = False
    document_digests: dict[str, str] = Field(default_factory=dict)
    revision: str | None = None
    # Evidence only: a permissive AI rule is not an invitation to work on an issue.
    contribution_guide: str | None = None
    owner_default_status: Literal["not-needed", "found", "unverified"] = "unverified"


def declaration_lines(text: str) -> list[str]:
    """Extract exact short policy declarations; do not try to parse arbitrary Markdown."""
    result = []
    heading = False
    for raw in text.replace("\r\n", "\n").split("\n"):
        # 4 spaces or a tab in the leading margin can be code, not prose.
        if not raw.strip(" \t"):
            continue
        if re.match(r"(?: {4}| *\t| {0,3}[-*] {5})", raw):
            return []
        line = raw.strip(" ")
        if not result and not heading and SCOPE_HEADING.fullmatch(line):
            heading = True
        else:
            result.append(re.sub(r"^[-*] +", "", line))
    return result


def policy_statements(text: str) -> list[str]:
    """Only a document made of recognized, unqualified statements can veto."""
    statements = [
        statement
        for line in declaration_lines(text)
        for statement in re.split(r"(?<=[.!?]) +", line)
    ]
    if all(any(pattern.fullmatch(line) for pattern in DECLARATIONS) for line in statements):
        return statements
    return []


def authoritative_ai_file(path: str, guide: str | None, *, pointer=False) -> bool:
    if path == guide:
        return True
    name = PurePosixPath(path).name.casefold().split(".")[0]
    return "/" not in path and (
        name in {"agents", "governance", "ai"}
        or (pointer and name == "readme")
        or name.startswith(("ai-", "ai_", "llm-", "llm_", "generative-ai", "generative_ai"))
    )


def authoritative_ai_links(link_sources, base, guide, roots):
    """A standalone rule pointer may delegate authority one hop, never a casual citation."""
    targets = set()
    for source, doc in link_sources.items():
        path = unquote(source[len(base) :]) if source.startswith(base) else source
        if not authoritative_ai_file(path, guide, pointer=True):
            continue
        lines = declaration_lines(doc.decode("utf-8", errors="replace"))
        if len(lines) == 1 and AI_POINTER.fullmatch(lines[0]):
            targets.update(policy_links(lines[0], source, root=policy_root(source, roots)))
    return targets


def participation(all_documents, guide, *, guide_verified):
    cues = {path for path, text in all_documents.items() if PARTICIPATION_CUE.search(text)}
    paths = sorted(cues | ({guide} if guide in all_documents else set()))
    if guide_verified and guide in all_documents:
        if any(
            PARTICIPATION_DENY.fullmatch(line) for line in policy_statements(all_documents[guide])
        ):
            return "prohibited", paths
    # Even a policy saying "welcome" requires a separate, scoped operator decision.
    return ("review" if cues else "unknown"), paths


def policy_root(source, roots):
    return next((root for root in roots if source.startswith(root)), None)


def policy_links(text, base, *, root=None):
    targets = LINK.findall(text)
    plain_text = LINK.sub("", text)
    targets.extend(("", url.rstrip(".,;")) for url in HTTP_LINK.findall(plain_text))
    for label, target in targets:
        if target.startswith("#"):
            continue
        try:
            # GitHub Markdown root-relative paths refer to the repository/ref,
            # not the github.com site. Only use an explicitly known source root.
            # Preserve dot segments here: read_link rejects traversal before any lookup.
            if (
                root
                and base.startswith(root)
                and target.startswith("/")
                and not target.startswith("//")
            ):
                url = urlsplit(root + target[1:])
            else:
                url = urlsplit(urljoin(base, target))
            if (
                url.scheme not in {"http", "https"}
                or not url.hostname
                or url.username
                or url.password
            ):
                continue
            if not (POLICY_LINK.search(label) or POLICY_LINK.search(unquote(url.path))):
                continue
            yield urlunsplit((url.scheme, url.netloc, url.path, "", ""))
        except ValueError:
            continue


def read_document(payload):
    if not isinstance(payload, dict) or payload.get("encoding") != "base64":
        return None
    if payload.get("size", 0) > MAX_DOCUMENT_BYTES:
        return None
    raw = base64.b64decode("".join(payload["content"].split()), validate=True)
    return raw if len(raw) <= MAX_DOCUMENT_BYTES else None


def policy_file_priority(path):
    name = PurePosixPath(path).name.casefold().split(".")[0]
    if name.startswith(("ai", "generative-ai", "generative_ai", "llm")):
        priority = 0
    elif name.startswith(("agents", "contributing")):
        priority = 1
    else:
        priority = 2
    return priority, path.count("/"), path.casefold(), path


def linked_ref(api, repo, parts, default_branch):
    path = "/".join(parts)
    if default_branch and path.startswith(default_branch + "/"):
        return default_branch, path[len(default_branch) + 1 :]
    first = parts[0]
    if len(parts) == 2 or re.fullmatch(r"[0-9a-fA-F]{40}", first):
        return first, "/".join(parts[1:])
    refs = api.get(f"/repos/{repo}/git/matching-refs/heads/{quote(first, safe='')}").json()
    if not isinstance(refs, list):
        raise DiscoveryError("Unexpected GitHub reference list.")
    prefix = "refs/heads/"
    branches = [item["ref"].removeprefix(prefix) for item in refs if item["ref"].startswith(prefix)]
    ref = max((name for name in branches if path.startswith(name + "/")), key=len, default=first)
    return ref, path[len(ref) + 1 :]


def read_link(api, url, repo, branch, documents):
    parsed = urlsplit(url)
    if parsed.scheme != "https":
        return None
    parts = unquote(parsed.path).strip("/").split("/")
    if parsed.netloc.lower() == "github.com" and len(parts) >= 5 and parts[2] == "blob":
        parts.pop(2)
    elif parsed.netloc.lower() != "raw.githubusercontent.com":
        return None
    if len(parts) < 4 or any(part in {"", ".", ".."} or "\\" in part for part in parts):
        return None
    target = repository("/".join(parts[:2]))
    default_branch = branch if target == repo else api.public_repo(target).get("default_branch")
    ref, name = linked_ref(api, target, parts[2:], default_branch)
    if target == repo and ref == branch and name in documents:
        return documents[name]
    payload = api.get(f"/repos/{target}/contents/{quote(name)}", params={"ref": ref}).json()
    return read_document(payload)


def guide_entry(entries):
    """Use GitHub's directory precedence; do not guess between same-directory guides."""
    by_directory = {directory: [] for directory in GUIDE_DIRS}
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            raise DiscoveryError("Invalid policy tree entry.")
        directory, _, name = entry["path"].rpartition("/")
        matches = by_directory.get(directory or ".")
        if matches is not None and name.casefold().split(".")[0] == "contributing":
            matches.append(entry)
    for matches in by_directory.values():
        if len(matches) > 1:
            raise DiscoveryError("Ambiguous contributing guidance.")
        if matches:
            return matches[0]
    return None


def owner_default_guide(api, repo):
    """Read at most metadata, one tree, and one immutable blob from the public .github repo."""
    owner_repo = f"{repo.split('/')[0]}/.github"
    if owner_repo == repo:
        return None, None, None, None
    branch = api.public_repo(owner_repo)["default_branch"]
    tree = api.get(
        f"/repos/{owner_repo}/git/trees/{quote(branch, safe='')}", params={"recursive": 1}
    ).json()
    if tree["truncated"] is not False or not isinstance(tree["tree"], list):
        raise DiscoveryError("Incomplete default community profile.")
    entry = guide_entry(tree["tree"])
    if not entry:
        return None, None, None, None
    root = f"https://github.com/{owner_repo}/blob/{quote(branch)}/"
    url = root + quote(entry["path"])
    if (
        entry.get("mode") not in {"100644", "100755"}
        or entry.get("type") != "blob"
        or not re.fullmatch("[0-9a-f]{40}", entry["sha"])
        or entry["size"] > MAX_DOCUMENT_BYTES
    ):
        return url, None, entry.get("sha"), root
    sha = entry["sha"]
    try:
        doc = read_document(api.get(f"/repos/{owner_repo}/git/blobs/{sha}").json())
    except ScanLimit:
        raise
    except DOCUMENT_ERRORS:
        doc = None
    return url, doc, sha, root


def read_rules(api, repo, metadata):
    branch = metadata.get("default_branch") or ""
    tree = {}
    try:
        tree = api.get(
            f"/repos/{repo}/git/trees/{quote(branch, safe='')}", params={"recursive": 1}
        ).json()
        entries = tree["tree"]
        limited = tree["truncated"]
        if not isinstance(entries, list) or not isinstance(limited, bool):
            raise DiscoveryError("Unexpected GitHub tree.")
    except ScanLimit:
        raise
    except DOCUMENT_ERRORS:
        entries = []
        limited = True
    candidates = {}
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            limited = True
            continue
        path = entry["path"]
        name = PurePosixPath(path).name
        if entry.get("type") != "blob" or entry.get("mode") not in {"100644", "100755"}:
            continue
        if not POLICY_FILE.fullmatch(name):
            continue
        if "/" in path and name.casefold().split(".")[0] in {
            "readme",
            "license",
            "licence",
            "copying",
        }:
            continue
        candidates[path] = entry

    paths = sorted(candidates, key=policy_file_priority)
    limited |= len(paths) > MAX_POLICY_FILES
    paths = paths[:MAX_POLICY_FILES]
    documents = {}
    unread = []
    for path in paths:
        entry = candidates[path]
        doc = None
        try:
            if entry["size"] <= MAX_DOCUMENT_BYTES and re.fullmatch("[0-9a-f]{40}", entry["sha"]):
                doc = read_document(api.get(f"/repos/{repo}/git/blobs/{entry['sha']}").json())
        except ScanLimit:
            raise
        except DOCUMENT_ERRORS:
            pass
        if doc is None:
            unread.append(path)
        else:
            documents[path] = doc

    base = f"https://github.com/{repo}/blob/{quote(branch)}/"
    roots = [base]
    link_sources = {base + quote(path): doc for path, doc in documents.items()}
    linked_documents = {}
    # An unreadable/ambiguous default is a coverage gap, never affirmative evidence.
    try:
        local_guide = guide_entry(entries)
    except DOCUMENT_ERRORS:
        limited = True
        local_guide = None
    guide = local_guide["path"] if local_guide else None
    owner_status = "not-needed" if guide else "unverified"
    if guide and guide not in documents:
        limited = True
    owner_blob = None
    if not guide and not limited:
        try:
            guide, inherited, owner_blob, owner_root = owner_default_guide(api, repo)
        except ScanLimit:
            raise
        except DOCUMENT_ERRORS:
            inherited = None
        if inherited is not None:
            owner_status = "found"
            roots.append(owner_root)
            link_sources[guide] = inherited
            linked_documents[guide] = inherited
        else:
            limited = True
    links = sorted(
        {
            url
            for source, doc in link_sources.items()
            for url in policy_links(
                doc.decode("utf-8", errors="replace"), source, root=policy_root(source, roots)
            )
        }
    )
    limited |= len(links) > MAX_POLICY_LINKS
    links = links[:MAX_POLICY_LINKS]
    unchecked = []
    remaining_links = set()
    for url in links:
        try:
            doc = read_link(api, url, repo, branch, documents)
        except ScanLimit:
            raise
        except DOCUMENT_ERRORS:
            doc = None
        if doc is None:
            unchecked.append(url)
        else:
            linked_documents[url] = doc
            remaining_links.update(
                policy_links(
                    doc.decode("utf-8", errors="replace"), url, root=policy_root(url, roots)
                )
            )
    remaining_links.difference_update(links)
    unchecked += sorted(remaining_links)[:MAX_POLICY_LINKS]
    limited |= bool(unread or unchecked)

    raw_documents = {**documents, **linked_documents}
    digests = {path: sha256(doc).hexdigest() for path, doc in sorted(raw_documents.items())}
    all_documents = {
        path: doc.decode("utf-8", errors="replace") for path, doc in raw_documents.items()
    }
    ai_documents = {
        path: text
        for path, text in all_documents.items()
        if AI.search(text) or AI.search(PurePosixPath(path).name.replace("_", "-"))
    }
    # A truncated tree cannot establish which guide wins GitHub's path precedence.
    verified_guide = guide if isinstance(tree, dict) and tree.get("truncated") is False else None
    ai_link_targets = authoritative_ai_links(link_sources, base, verified_guide, roots)

    hard_ai_denial = any(
        (authoritative_ai_file(path, verified_guide) or path in ai_link_targets)
        and any(DENY.fullmatch(line) for line in policy_statements(text))
        for path, text in ai_documents.items()
    )
    external, external_sources = participation(
        all_documents, guide, guide_verified=verified_guide is not None
    )
    ai: PolicyState = "unknown"
    if hard_ai_denial:
        ai = "prohibited"
    elif ai_documents or limited:
        ai = "review"
        # Auto-clear only a complete, unconditional statement in a local policy file.
        if (
            ai_documents
            and not limited
            and all(
                path in documents
                and "/" not in path
                and PurePosixPath(path).name.casefold().startswith(("ai-", "ai_", "generative-ai"))
                and len(lines := declaration_lines(text)) == 1
                and PERMIT.fullmatch(lines[0])
                for path, text in ai_documents.items()
            )
        ):
            ai = "permitted"

    def mentions(pattern):
        return any(re.search(pattern, text, re.I) for text in all_documents.values())

    license_id = (metadata.get("license") or {}).get("spdx_id") or "unknown"
    # Incomplete reads must not silently reuse a previous confirmation after the
    # relevant blob changes, including candidates omitted by MAX_POLICY_FILES.
    entries_observed = sorted((path, item.get("sha")) for path, item in candidates.items())
    manifest = [
        POLICY_EVALUATOR_VERSION,
        repo,
        branch,
        digests,
        entries_observed,
        sorted(unread),
        links,
        unchecked,
        limited,
        guide,
        owner_status,
        owner_blob,
        license_id,
        ai,
        external,
        tree.get("sha") if isinstance(tree, dict) and tree.get("truncated") else None,
    ]
    return Rules(
        license=license_id,
        files=sorted(paths),
        contribution_guide=guide,
        owner_default_status=owner_status,
        ai=ai,
        ai_sources=sorted(ai_documents),
        participation_signal=external,
        participation_sources=external_sources,
        unread_files=sorted(unread),
        policy_links=links,
        unchecked_links=unchecked,
        coverage_limited=limited,
        document_digests=digests,
        revision=sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest(),
        test_directory=any(
            isinstance(e, dict)
            and e.get("type") == "tree"
            and e.get("path") in ("tests", "test", "__tests__", "testing")
            for e in entries
        ),
        requires_tests=mentions(r"(?:must|should|required|include|add|write|run).{0,45}\btests?\b"),
        signoff_mentioned=mentions(r"\b(?:developer certificate of origin|dco|signed-off-by)\b"),
        cla_mentioned=mentions(r"\b(?:contributor license agreement|cla)\b"),
    )
