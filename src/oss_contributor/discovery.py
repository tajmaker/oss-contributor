from datetime import UTC, datetime
from itertools import islice

from .analysis import observe, validate_issue
from .github import DiscoveryError, GitHubStatus, repository
from .policies import read_rules
from .storage import cached_open, find, save

# GitHub answers 301 for an issue transferred to another repository and 404 or
# 410 for a deleted or hidden one. None of them can be worked on at this address.
GONE = {301, 404, 410}


def scan_repo(api, conn, repo, languages, labels, limit):
    checked = datetime.now(UTC)
    metadata = api.public_repo(repo)
    if languages and (metadata.get("language") or "").casefold() not in languages:
        return 0
    params = {"state": "open", "sort": "updated", "direction": "desc"}
    if labels:
        params["labels"] = ",".join(labels)

    def open_issues():
        for raw in api.pages(f"/repos/{repo}/issues", **params):
            if "pull_request" in raw:
                if not isinstance(raw["pull_request"], dict):
                    raise DiscoveryError(f"Invalid GitHub issue evidence for {repo}.")
                continue
            yield validate_issue(raw, repo, open_only=True)

    issues = list(islice(open_issues(), limit))
    seen = {issue["number"] for issue in issues}
    cached = list(islice((i for i in cached_open(conn, repo) if i.number not in seen), limit))
    if issues or cached:
        rules = read_rules(api, repo, metadata)
        records = [observe(api, repo, issue, rules, checked) for issue in issues]
        for previous in cached:
            try:
                raw = api.get(f"/repos/{repo}/issues/{previous.number}").json()
            except GitHubStatus as exc:
                if exc.status not in GONE:
                    raise
                record = previous.model_copy(
                    update={"state": "unavailable", "checked": checked, "rules": rules}
                )
            else:
                record = observe(
                    api, repo, validate_issue(raw, repo, number=previous.number), rules, checked
                )
            records.append(record)
        save(conn, records)
    return len(issues)


def split_key(key):
    repo, delimiter, number = key.rpartition("#")
    if not delimiter or not number.isascii() or not number.isdigit() or not 0 < int(number) < 2**63:
        raise DiscoveryError("Expected an issue such as owner/repo#123.")
    return repository(repo), int(number)


def refresh(api, conn, key):
    checked = datetime.now(UTC)
    repo, number = split_key(key)
    metadata = api.public_repo(repo)
    try:
        raw = api.get(f"/repos/{repo}/issues/{number}").json()
    except GitHubStatus as exc:
        if exc.status in GONE and (previous := find(conn, repo, number)) is not None:
            save(conn, [previous.model_copy(update={"state": "unavailable", "checked": checked})])
        if exc.status == 301:
            raise DiscoveryError(
                f"{repo}#{number} was moved to another repository (HTTP 301). "
                "Open it on GitHub to find its new address."
            ) from None
        raise
    raw = validate_issue(raw, repo, number=number)
    issue = observe(api, repo, raw, read_rules(api, repo, metadata), checked)
    if save(conn, [issue]) != 1:
        raise DiscoveryError(
            "A newer observation or conflicting timestamp is cached. Refresh again."
        )
    return issue
