from datetime import UTC, datetime
from functools import partial
from itertools import islice

from .analysis import observe, validate_issue
from .github import DiscoveryError, GitHubStatus, ScanLimit, repository
from .policies import read_rules
from .storage import cached_open, find, save

# GitHub answers 301 for an issue transferred to another repository and 404 or
# 410 for a deleted or hidden one. None of them can be worked on at this address.
GONE = {301, 404, 410}


def unread_rules(rules):
    return (
        f"The project's files could not be read ({rules.files_error}), so its rules are not "
        "known. Run the command again."
    )


def scan_repo(api, conn, repo, languages, labels, limit, login=None):
    """Return the number of open issues observed and a message for each failed one."""
    checked = datetime.now(UTC)
    metadata = api.public_repo(repo)
    if languages and (metadata.get("language") or "").casefold() not in languages:
        return 0, []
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
    if not issues and not cached:
        return 0, []
    rules = read_rules(api, repo, metadata)
    if rules.files_error:
        # Earlier records may hold rules that this run could not see. Keep them.
        raise DiscoveryError(unread_rules(rules))

    def reconcile(previous):
        try:
            raw = api.get(f"/repos/{repo}/issues/{previous.number}").json()
        except GitHubStatus as exc:
            if exc.status not in GONE:
                raise
            return previous.model_copy(
                update={"state": "unavailable", "checked": checked, "rules": rules}
            )
        raw = validate_issue(raw, repo, number=previous.number)
        return observe(api, repo, raw, rules, checked, login)

    work = [
        (raw["number"], partial(observe, api, repo, raw, rules, checked, login)) for raw in issues
    ]
    work += [(issue.number, partial(reconcile, issue)) for issue in cached]
    records = []
    failures = []
    try:
        for number, observation in work:
            try:
                records.append(observation())
            except ScanLimit as exc:
                raise ScanLimit(
                    f"{exc} {repo}: saved {len(records)} of {len(work)} issues."
                ) from None
            except DiscoveryError as exc:
                failures.append(f"{repo}#{number}: {exc}")
            except (ValueError, KeyError, TypeError):
                failures.append(f"{repo}#{number}: unexpected response.")
    finally:
        # A failed issue keeps its previous record; completed ones are not lost with it.
        save(conn, records)
    return sum(record.number in seen for record in records), failures


def split_key(key):
    repo, delimiter, number = key.rpartition("#")
    if not delimiter or not number.isascii() or not number.isdigit() or not 0 < int(number) < 2**63:
        raise DiscoveryError("Expected an issue such as owner/repo#123.")
    return repository(repo), int(number)


def refresh(api, conn, key, login=None):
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
    issue = observe(api, repo, raw, read_rules(api, repo, metadata), checked, login)
    if save(conn, [issue]) != 1:
        raise DiscoveryError(
            "A newer observation or conflicting timestamp is cached. Refresh again."
        )
    return issue
