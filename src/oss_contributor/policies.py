import base64
import re
from pathlib import PurePosixPath
from typing import Literal
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

from pydantic import BaseModel, Field

from .github import DiscoveryError, GitHubStatus, repository

PolicyState = Literal["unknown", "review", "permitted", "prohibited"]
MAX_POLICY_FILES = 24
MAX_POLICY_LINKS = 8
MAX_DOCUMENT_BYTES = 500_000
POLICY_FILE = re.compile(
    r"(contributing(?:[-_](?:guidelines|guide|policy))?|agents|readme|governance|"
    r"(?:generative[-_])?ai(?:[-_](?:policy|usage|guidelines|contributions?))?|"
    r"ai[-_]assisted[-_]contributions?|llm[-_](?:policy|guidelines)|license|licence|copying)"
    r"(?:\.(?:md|mdx|rst|txt|adoc))?",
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
    test_directory: bool
    requires_tests: bool
    unread_files: list[str]
    signoff_mentioned: bool
    cla_mentioned: bool
    policy_links: list[str] = Field(default_factory=list)
    unchecked_links: list[str] = Field(default_factory=list)
    coverage_limited: bool = False


def policy_links(text, base):
    targets = LINK.findall(text)
    plain_text = LINK.sub("", text)
    targets.extend(("", url.rstrip(".,;")) for url in HTTP_LINK.findall(plain_text))
    for label, target in targets:
        if target.startswith("#"):
            continue
        try:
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
    if payload.get("encoding") != "base64" or payload.get("size", 0) > MAX_DOCUMENT_BYTES:
        return None
    return base64.b64decode(payload["content"]).decode("utf-8", errors="replace")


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
    try:
        target = repository("/".join(parts[:2]))
    except DiscoveryError:
        return None
    subpath = "/".join(parts[2:])
    if target == repo and subpath.startswith(branch + "/"):
        ref, name = branch, subpath[len(branch) + 1 :]
        if name in documents:
            return documents[name]
    else:
        ref, name = parts[2], "/".join(parts[3:])
    try:
        if target != repo:
            metadata = api.get(f"/repos/{target}").json()
            if metadata.get("visibility") != "public" or metadata.get("private") is not False:
                return None
            default_branch = metadata.get("default_branch")
            if default_branch and subpath.startswith(default_branch + "/"):
                ref, name = default_branch, subpath[len(default_branch) + 1 :]
        payload = api.get(f"/repos/{target}/contents/{quote(name)}", params={"ref": ref}).json()
    except GitHubStatus as exc:
        if exc.status in {403, 404, 410, 422}:
            return None
        raise
    return read_document(payload)


def read_rules(api, repo, metadata):
    branch = metadata["default_branch"]
    tree = api.get(
        f"/repos/{repo}/git/trees/{quote(branch, safe='')}", params={"recursive": 1}
    ).json()
    entries = tree["tree"]
    candidates = {}
    for entry in entries:
        name = PurePosixPath(entry["path"]).name
        if entry["type"] != "blob" or entry["mode"] not in {"100644", "100755"}:
            continue
        if not POLICY_FILE.fullmatch(name):
            continue
        if "/" in entry["path"] and name.casefold().split(".")[0] in {
            "readme",
            "license",
            "licence",
            "copying",
        }:
            continue
        candidates[entry["path"]] = entry

    paths = sorted(candidates, key=lambda path: (path.count("/"), path.casefold()))
    limited = tree["truncated"] or len(paths) > MAX_POLICY_FILES
    paths = paths[:MAX_POLICY_FILES]
    documents = {}
    unread = []
    for path in paths:
        entry = candidates[path]
        if entry["size"] <= MAX_DOCUMENT_BYTES and re.fullmatch("[0-9a-f]{40}", entry["sha"]):
            doc = read_document(api.get(f"/repos/{repo}/git/blobs/{entry['sha']}").json())
            if doc is not None:
                documents[path] = doc
                continue
        unread.append(path)

    base = f"https://github.com/{repo}/blob/{quote(branch)}/"
    links = sorted(
        {url for path, text in documents.items() for url in policy_links(text, base + quote(path))}
    )
    limited |= len(links) > MAX_POLICY_LINKS
    links = links[:MAX_POLICY_LINKS]
    unchecked = []
    linked_documents = {}
    remaining_links = set()
    for url in links:
        text = read_link(api, url, repo, branch, documents)
        if text is None:
            unchecked.append(url)
        else:
            linked_documents[url] = text
            remaining_links.update(policy_links(text, url))
    remaining_links.difference_update(links)
    limited |= bool(remaining_links)

    all_documents = {**documents, **linked_documents}
    ai_documents = {
        path: text
        for path, text in all_documents.items()
        if AI.search(text) or AI.search(PurePosixPath(path).name)
    }
    ai: PolicyState = "unknown"
    if any(DENY.search(text) for text in ai_documents.values()):
        ai = "prohibited"
    elif ai_documents or limited or unread or unchecked:
        ai = "review"
        # Auto-clear only a complete, unconditional statement in a local policy file.
        if (
            ai_documents
            and not (limited or unread or unchecked)
            and all(
                path in documents
                and PurePosixPath(path).name.casefold().startswith(("ai-", "ai_", "generative-ai"))
                and PERMIT.fullmatch(text.strip())
                for path, text in ai_documents.items()
            )
        ):
            ai = "permitted"

    def mentions(pattern):
        return any(re.search(pattern, text, re.I) for text in all_documents.values())

    return Rules(
        license=(metadata.get("license") or {}).get("spdx_id") or "unknown",
        files=sorted(paths),
        ai=ai,
        ai_sources=sorted(ai_documents),
        unread_files=sorted(unread),
        policy_links=links,
        unchecked_links=unchecked + sorted(remaining_links)[:MAX_POLICY_LINKS],
        coverage_limited=limited,
        test_directory=any(
            e["type"] == "tree" and e["path"] in {"tests", "test", "__tests__", "testing"}
            for e in entries
        ),
        requires_tests=mentions(r"(?:must|should|required|include|add|write|run).{0,45}\btests?\b"),
        signoff_mentioned=mentions(r"\b(?:developer certificate of origin|dco|signed-off-by)\b"),
        cla_mentioned=mentions(r"\b(?:contributor license agreement|cla)\b"),
    )
