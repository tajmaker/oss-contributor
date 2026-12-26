import base64
import json
import re
import unicodedata
from hashlib import sha1, sha256
from pathlib import PurePosixPath
from typing import Literal
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

from pydantic import BaseModel, Field

from .ai_policy import AI, DISCLOSE, REFUSE, paragraphs, restrictions
from .github import DiscoveryError, GitHubStatus, ScanLimit, failure_reason, repository

PolicyState = Literal["unknown", "review", "permitted", "prohibited"]
ParticipationSignal = Literal["unknown", "review", "prohibited"]
POLICY_EVALUATOR_VERSION = 7
MAX_POLICY_FILES = 24
MAX_POLICY_LINKS = 8
MAX_DOCUMENT_BYTES = 500_000
MAX_AI_QUOTES = 8
MAX_QUOTE_LENGTH = 300
MAX_SYMLINK_BYTES = 4096
GUIDE_DIRS = (".github", ".", "docs")
PULL_TEMPLATE = "pull_request_template"
# Copies of other projects bring their own rules, which do not apply here.
VENDOR_DIRS = {"vendor", "node_modules", "third_party", "third-party", "thirdparty", "3rdparty"}
DOCUMENT_ERRORS = (DiscoveryError, ValueError, KeyError, TypeError)
POLICY_FILE = re.compile(
    r"(contributing(?:[-_](?:guidelines|guide|policy))?|agents|readme|governance|"
    r"(?:generative[-_])?ai(?:[-_](?:policy|usage|guidelines|contributions?))?|"
    r"ai[-_]assisted[-_]contributions?|llm[-_](?:policy|guidelines)|license|licence|copying|"
    r"pull_request_template)"
    r"(?:\.(?:md|mdx|rst|txt|adoc))?",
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
    r"(?:(?:please )?(?:see|follow|read|review) (?:our |the )?|"
    r"(?:the|our) (?:full )?(?:AI )?policy is (?:at|in) )?"
    r"\[[^\[\]]*\b(?:AI[ _-](?:policy|guidelines)|LLM[ _-]policy)(?:\.\w+)?\]"
    r"\(<?[^<>\s)]+>?\)[.]?",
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


# A rules file linked from binding guidance may have any name that mentions AI.
AI_DOCUMENT_PATH = re.compile(
    r"/(?:[^/]*[-_. ])?(?:ai|llms?|genai|generative)(?:[-_. ][^/]*)?\.(?:md|mdx|rst|txt|adoc)", re.I
)


class GuideSymlink(BaseModel):
    status: Literal["resolved", "unresolved"] = "unresolved"
    alias_sha: str | None = None
    target_path: str | None = None
    target_sha: str | None = None
    target_mode: str | None = None
    tree_sha: str | None = None


class PolicyQuote(BaseModel):
    """A sentence from a policy document, for the operator to read in context.

    `ban` marks an unconditional refusal in a document that binds the project.
    """

    source: str
    text: str
    ban: bool


class Rules(BaseModel):
    license: str
    files: list[str]
    ai: PolicyState
    ai_sources: list[str]
    ai_quotes: list[PolicyQuote] = Field(default_factory=list)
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
    # Why the project's list of files is missing. Then no rule was looked for at all.
    files_error: str | None = None
    # Files and links that failed to load, with the reason.
    read_errors: dict[str, str] = Field(default_factory=dict)
    document_digests: dict[str, str] = Field(default_factory=dict)
    revision: str | None = None
    # Evidence only: a permissive AI rule is not an invitation to work on an issue.
    contribution_guide: str | None = None
    guide_symlink: GuideSymlink | None = None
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
    if name == PULL_TEMPLATE:
        return PurePosixPath(path).parent.as_posix() in GUIDE_DIRS
    return PurePosixPath(path).parent.as_posix() in {".", ".github"} and (
        name in {"agents", "governance", "ai"}
        or (pointer and name == "readme")
        or name.startswith(("ai-", "ai_", "llm-", "llm_", "generative-ai", "generative_ai"))
    )


def ai_policy_quotes(ai_documents, guide, link_targets):
    """Pick the sentences to show: bans, the strictest limit, disclosure, then the rest.

    Only bans decide anything, so the order of the others cannot change the result.
    """
    ranked = []
    for path in sorted(ai_documents, key=policy_file_priority):
        name = PurePosixPath(path).name.casefold().split(".")[0]
        if name in {"license", "licence", "copying"}:
            continue
        binding = authoritative_ai_file(path, guide) or path in link_targets
        # A README speaks for the project in its section on contributing, not in a slogan.
        readme = authoritative_ai_file(path, guide, pointer=True)
        priority = policy_file_priority(path)[0]
        for found in restrictions(
            ai_documents[path],
            rules_document=binding or priority < 2,
            ai_document=not priority,
            # Every heading of AGENTS.md may name AI; its rules are about writing code.
            ai_sections=(binding or priority < 2) and name != "agents",
        ):
            ban = found.ban and (binding or (readme and found.about_contributing))
            quote = PolicyQuote(source=path, text=found.text[:MAX_QUOTE_LENGTH], ban=ban)
            ranked.append((not ban, not found.ban, *found.order, not binding, quote))
    ranked.sort(key=lambda item: item[:-1])
    # Many limits must not push the duty to disclose AI use out of the list.
    for kind in (DISCLOSE, REFUSE):
        first = next((item for item in ranked if item[1] and item[2] == kind), None)
        if first:
            ranked.remove(first)
            ranked.insert(sum(not item[1] for item in ranked), first)
    # A document that is also linked appears twice; keep the first copy of a sentence.
    unique = {}
    for *_, quote in ranked:
        unique.setdefault(quote.text, quote)
    return list(unique.values())[:MAX_AI_QUOTES]


def authoritative_ai_links(link_sources, base, guide, roots):
    """A standalone rule pointer may delegate authority one hop, never a casual citation."""
    targets = set()
    for source, doc in link_sources.items():
        path = unquote(source[len(base) :]) if source.startswith(base) else source
        if not authoritative_ai_file(path, guide, pointer=True):
            continue
        for block in paragraphs(doc.decode("utf-8", errors="replace")):
            for sentence in block.sentences:
                if AI_POINTER.fullmatch(sentence):
                    root = policy_root(source, roots)
                    targets.update(policy_links(sentence, source, root=root, binding=True))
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


def policy_links(text, base, *, root=None, binding=False):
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
            # An underscore is a word character: AI_POLICY.md has to read as "AI POLICY.md".
            path = unquote(url.path)
            if not any(POLICY_LINK.search(name.replace("_", " ")) for name in (label, path)) and (
                not binding
                or url.netloc.lower() not in {"github.com", "raw.githubusercontent.com"}
                or not AI_DOCUMENT_PATH.search(path)
            ):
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
    elif name.startswith(("agents", "contributing", PULL_TEMPLATE)):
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


def valid_sha(value):
    return value if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value) else None


def guide_symlink_present(entries):
    return any(
        isinstance(e, dict)
        and e.get("mode") == "120000"
        and isinstance(path := e.get("path"), str)
        and PurePosixPath(path).parent.as_posix() in GUIDE_DIRS
        and PurePosixPath(path).name.casefold().split(".")[0] == "contributing"
        for e in entries
    )


def symlink_target(path, raw):
    """One literal, bounded POSIX-relative target, never a URL or local path."""
    target = raw.decode("utf-8", errors="strict")
    if (
        not target
        or target.startswith("/")
        or any(unicodedata.category(c) in {"Cc", "Cf"} or c in "\\:" for c in target)
    ):
        return None
    parts = path.split("/")[:-1]
    descended = False
    for part in target.split("/"):
        if part == ".":
            continue
        if part == "..":
            if not parts or descended:
                return None
            parts.pop()
        elif not part:
            return None
        else:
            parts.append(part)
            descended = True
    return "/".join(parts) or None


def verified_blob(api, repo, entry, limit, cached=None):
    sha = valid_sha(entry.get("sha"))
    size = entry.get("size")
    if not sha or type(size) is not int or not 0 <= size <= limit:
        return None
    raw = cached
    if raw is None:
        raw = read_document(api.get(f"/repos/{repo}/git/blobs/{sha}").json())
    if raw is None or len(raw) != size:
        return None
    prefix = f"blob {len(raw)}\0".encode("ascii")
    return raw if sha1(prefix + raw, usedforsecurity=False).hexdigest() == sha else None


def resolve_guide_symlink(api, repo, tree, entry, documents, budget):
    evidence = GuideSymlink(
        alias_sha=valid_sha(entry.get("sha")), tree_sha=valid_sha(tree.get("sha"))
    )
    if (
        tree.get("truncated") is not False
        or not evidence.tree_sha
        or budget < 1
        or entry.get("type") != "blob"
    ):
        return None, None, evidence
    try:
        raw = verified_blob(api, repo, entry, MAX_SYMLINK_BYTES)
        target = symlink_target(entry["path"], raw) if raw is not None else None
        if target is None:
            return None, None, evidence
        evidence.target_path = target

        def parents(path):
            parts = path.split("/")
            return {"/".join(parts[:end]) for end in range(1, len(parts))}

        # Exact, unambiguous same-tree directory and file identities only.
        prefixes = parents(target) | parents(entry["path"])
        required = prefixes | {target}
        observed = {}
        for item in tree["tree"]:
            if (
                isinstance(item, dict)
                and isinstance(name := item.get("path"), str)
                and name in required
            ):
                if name in observed:
                    return None, None, evidence
                observed[name] = item
        for prefix in prefixes:
            parent = observed.get(prefix, {})
            if parent.get("type") != "tree" or parent.get("mode") != "040000":
                return None, None, evidence
        if target not in observed:
            return None, None, evidence
        dest = observed[target]
        evidence.target_sha = valid_sha(dest.get("sha"))
        mode = dest.get("mode")
        evidence.target_mode = mode if isinstance(mode, str) else None
        if dest.get("type") != "blob" or mode not in {"100644", "100755"}:
            return None, None, evidence
        cached = documents.get(target)
        if cached is None and budget < 2:
            return None, None, evidence
        doc = verified_blob(api, repo, dest, MAX_DOCUMENT_BYTES, cached=cached)
        if doc is not None:
            evidence.status = "resolved"
            evidence.tree_sha = None
            return target, doc, evidence
    except ScanLimit:
        raise
    except DOCUMENT_ERRORS:
        pass
    return None, None, evidence


def selected_guide_link(url, alias):
    """Match the known selected alias, including raw GitHub's equivalent URL."""
    if not alias:
        return False
    parsed = urlsplit(url)
    parts = unquote(parsed.path).strip("/").split("/")
    expected = unquote(urlsplit(alias).path).strip("/").split("/")
    if parsed.scheme != "https":
        return False
    if parsed.netloc.lower() == "raw.githubusercontent.com":
        expected.pop(2)
    elif parsed.netloc.lower() != "github.com":
        return False
    return [part.casefold() for part in parts[:2]] == [
        part.casefold() for part in expected[:2]
    ] and parts[2:] == expected[2:]


class OwnerTreeIncomplete(DiscoveryError):
    """An observed owner tree is unusable; retain its revision if trustworthy."""

    def __init__(self, state, tree_sha=None):
        super().__init__("Incomplete default community profile.")
        self.evidence = {"state": state, "sha": valid_sha(tree_sha)}


def owner_default_guide(api, repo):
    """Read one public owner tree and at most two immutable guide blobs."""
    owner_repo = f"{repo.split('/')[0]}/.github"
    if owner_repo == repo:
        return None, None, None, None, None, None
    branch = api.public_repo(owner_repo)["default_branch"]
    tree = api.get(
        f"/repos/{owner_repo}/git/trees/{quote(branch, safe='')}", params={"recursive": 1}
    ).json()
    if (
        not isinstance(tree, dict)
        or not isinstance(entries := tree.get("tree"), list)
        or type(tree.get("truncated")) is not bool
    ):
        raise OwnerTreeIncomplete("malformed")
    root = f"https://github.com/{owner_repo}/blob/{quote(branch)}/"
    try:
        entry = guide_entry(entries)
    except DOCUMENT_ERRORS:
        if guide_symlink_present(entries):
            return None, None, None, root, None, GuideSymlink(tree_sha=valid_sha(tree.get("sha")))
        raise OwnerTreeIncomplete("unverified", tree.get("sha")) from None
    if not entry:
        if tree["truncated"] is not False:
            raise OwnerTreeIncomplete("truncated", tree.get("sha"))
        return None, None, None, None, None, None
    url = root + quote(entry["path"])
    if entry.get("mode") == "120000":
        target, doc, evidence = resolve_guide_symlink(api, owner_repo, tree, entry, {}, 2)
        return (
            url,
            doc,
            evidence.alias_sha,
            root,
            root + quote(target) if target else None,
            evidence,
        )
    if tree["truncated"] is not False:
        raise OwnerTreeIncomplete("truncated", tree.get("sha"))
    if (
        entry.get("mode") not in {"100644", "100755"}
        or entry.get("type") != "blob"
        or not re.fullmatch(r"[0-9a-f]{40}", entry["sha"])
        or entry["size"] > MAX_DOCUMENT_BYTES
    ):
        return url, None, entry.get("sha"), root, None, None
    sha = entry["sha"]
    try:
        doc = read_document(api.get(f"/repos/{owner_repo}/git/blobs/{sha}").json())
    except ScanLimit:
        raise
    except DOCUMENT_ERRORS:
        doc = None
    return url, doc, sha, root, url, None


def read_rules(api, repo, metadata):
    branch = metadata.get("default_branch") or ""
    tree = {}
    files_error = None
    read_errors = {}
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
    except DOCUMENT_ERRORS as exc:
        entries = []
        limited = True
        files_error = failure_reason(exc)
    if entries and limited:
        read_errors[f"https://github.com/{repo}"] = "GitHub listed only a part of the files"
    candidates = {}
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            limited = True
            continue
        path = entry["path"]
        *parents, name = path.split("/")
        if VENDOR_DIRS.intersection(part.casefold() for part in parents):
            continue
        if entry.get("type") != "blob" or entry.get("mode") not in {"100644", "100755"}:
            continue
        if not POLICY_FILE.fullmatch(name):
            continue
        directory = "/".join(parents) or "."
        if name.casefold().startswith(PULL_TEMPLATE) and directory not in GUIDE_DIRS:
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
        except DOCUMENT_ERRORS as exc:
            read_errors[path] = failure_reason(exc)
        if doc is None:
            unread.append(path)
        else:
            documents[path] = doc

    base = f"https://github.com/{repo}/blob/{quote(branch)}/"
    roots = [base]
    linked_documents = {}
    guide_symlink = None
    # An unreadable/ambiguous default is a coverage gap, never affirmative evidence.
    try:
        local_guide = guide_entry(entries)
    except DOCUMENT_ERRORS:
        limited = True
        local_guide = None
        if guide_symlink_present(entries):
            guide_symlink = GuideSymlink(tree_sha=valid_sha(tree.get("sha")))
    guide = local_guide["path"] if local_guide else None
    effective_guide = guide
    owner_status = "not-needed" if guide else "unverified"
    if local_guide and local_guide.get("mode") == "120000":
        target, doc, guide_symlink = resolve_guide_symlink(
            api, repo, tree, local_guide, documents, MAX_POLICY_FILES - len(paths)
        )
        effective_guide = target
        if doc is not None:
            documents[target] = doc
            if target not in paths:
                paths.append(target)
        else:
            unread.append(guide)
            limited = True
    elif guide and guide not in documents:
        limited = True
    link_sources = {base + quote(path): doc for path, doc in documents.items()}
    owner_blob = None
    owner_tree_gap = None
    owner_url = f"https://github.com/{repo.split('/')[0]}/.github"
    if not guide and not limited:
        try:
            guide, inherited, owner_blob, owner_root, effective_guide, guide_symlink = (
                owner_default_guide(api, repo)
            )
        except ScanLimit:
            raise
        except OwnerTreeIncomplete as exc:
            owner_tree_gap = exc.evidence
            inherited = None
            read_errors[owner_url] = "unexpected response"
        except DOCUMENT_ERRORS as exc:
            inherited = None
            # Most owners have no shared guide: a missing repository is not a failure.
            if not isinstance(exc, GitHubStatus) or exc.status != 404:
                read_errors[owner_url] = failure_reason(exc)
        if inherited is not None:
            owner_status = "found"
            roots.append(owner_root)
            link_sources[effective_guide] = inherited
            linked_documents[effective_guide] = inherited
        else:
            if guide_symlink is not None and guide:
                unread.append(guide)
            elif guide:
                read_errors[guide] = "failed to load"
            limited = True
    alias_url = None
    effective_url = None
    if guide_symlink and guide:
        alias_url = guide if guide.startswith("https://") else base + quote(guide)
        if guide_symlink.status == "resolved":
            effective_url = (
                effective_guide
                if effective_guide.startswith("https://")
                else base + quote(effective_guide)
            )
    # With more links than the limit, those from binding guidance and on AI come first.
    link_order = {}
    for source, doc in link_sources.items():
        path = unquote(source[len(base) :]) if source.startswith(base) else source
        binding = authoritative_ai_file(path, effective_guide)
        for url in policy_links(
            doc.decode("utf-8", errors="replace"),
            source,
            root=policy_root(source, roots),
            binding=binding,
        ):
            order = (not binding, not AI.search(re.sub(r"[-_/.]", " ", urlsplit(url).path)), url)
            link_order[url] = min(order, link_order.get(url, order))
    links = sorted(link_order, key=link_order.get)
    limited |= len(links) > MAX_POLICY_LINKS
    links = sorted(links[:MAX_POLICY_LINKS])
    unchecked = []
    remaining_links = set()
    for url in links:
        source_url = url
        try:
            if selected_guide_link(url, alias_url):
                # Contents API can follow symlinks against a mutable ref.
                source_url = effective_url or url
                doc = link_sources.get(effective_url) if effective_url else None
            elif selected_guide_link(url, effective_url):
                source_url = effective_url
                doc = link_sources[effective_url]
            else:
                doc = read_link(api, url, repo, branch, documents)
        except ScanLimit:
            raise
        except DOCUMENT_ERRORS as exc:
            doc = None
            read_errors[url] = failure_reason(exc)
        if doc is None:
            unchecked.append(url)
        else:
            linked_documents[url] = doc
            remaining_links.update(
                policy_links(
                    doc.decode("utf-8", errors="replace"),
                    source_url,
                    root=policy_root(source_url, roots),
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
    verified_guide = (
        effective_guide if isinstance(tree, dict) and tree.get("truncated") is False else None
    )
    ai_link_targets = authoritative_ai_links(link_sources, base, verified_guide, roots)

    ai_quotes = ai_policy_quotes(ai_documents, verified_guide, ai_link_targets)
    hard_ai_denial = any(quote.ban for quote in ai_quotes)
    external, external_sources = participation(
        all_documents, effective_guide, guide_verified=verified_guide is not None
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
        owner_tree_gap,
        guide_symlink.model_dump() if guide_symlink is not None else None,
        license_id,
        ai,
        external,
        tree.get("sha") if isinstance(tree, dict) and tree.get("truncated") else None,
    ]
    revision = sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    if (
        files_error
        or (owner_tree_gap is not None and not owner_tree_gap["sha"])
        or (guide_symlink and guide_symlink.status == "unresolved" and not guide_symlink.tree_sha)
    ):
        # No trustworthy revision to bind a manual review to.
        revision = None
    return Rules(
        license=license_id,
        files=sorted(paths),
        contribution_guide=guide,
        guide_symlink=guide_symlink,
        owner_default_status=owner_status,
        ai=ai,
        ai_sources=sorted(ai_documents),
        ai_quotes=ai_quotes,
        participation_signal=external,
        participation_sources=external_sources,
        unread_files=sorted(unread),
        policy_links=links,
        unchecked_links=unchecked,
        coverage_limited=limited,
        files_error=files_error,
        read_errors=read_errors,
        document_digests=digests,
        revision=revision,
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
