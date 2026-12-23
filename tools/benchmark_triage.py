"""Measure triage signals using a frozen, independently specified synthetic suite."""

import argparse
import base64
import json
from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from typer.testing import CliRunner

from oss_contributor import cli
from oss_contributor.github import DEFAULT_REQUEST_BUDGET, GitHub

FIXTURE = Path(__file__).with_name("triage_benchmark_cases.json")
ORACLE_SHA256 = "16679d71f7542d68fff9c21a8bf885d889b3df65ac1c21e36d0af0f4ff65bd2e"
API = "https://api.github.com"
STAMP = "2026-01-01T10:00:00Z"
BLOCK = "HARD BLOCK"
REVIEW = "REVIEW"
CLEAR = "NO OBSERVED CONFLICT"
UNKNOWN = "UNKNOWN"
BASE_POLICY = "AI-assisted contributions are permitted."
BASE_GUIDE = "External contributors are welcome to work on issues labelled help wanted."


def oracle():
    raw = FIXTURE.read_bytes()
    digest = sha256(raw).hexdigest()
    if digest != ORACLE_SHA256:
        raise RuntimeError("The benchmark fixture differs from the frozen oracle.")
    payload = json.loads(raw)
    cases = payload["cases"]
    if (
        payload["version"] != 1
        or not 30 <= len(cases) <= 50
        or len({c["id"] for c in cases}) != len(cases)
        or any(c["expected"] not in {BLOCK, REVIEW, CLEAR, UNKNOWN} for c in cases)
    ):
        raise RuntimeError("Malformed benchmark oracle.")
    return cases


class Fixture:
    """A mutable, isolated synthetic GitHub snapshot; never observes a network."""

    def __init__(self, case_id, data):
        self.repo = f"example/triage-{case_id.lower()}"
        self.root = f"/repos/{self.repo}"
        self.data = dict(data)
        self.request_count = 0
        self.policy = self.data.get("policy", BASE_POLICY)
        self.body = "Steps to reproduce: open the fictional preview."
        self.guide = self.data.get("guide", BASE_GUIDE)

    @property
    def key(self):
        return f"{self.repo}#1"

    def timeline(self):
        data = self.data
        events = []
        if comment := data.get("comment"):
            events.append(
                {
                    "id": 203,
                    "event": "commented",
                    "created_at": STAMP,
                    "updated_at": STAMP,
                    "body": comment,
                    "author_association": "MEMBER" if data.get("maintainer") else "NONE",
                    "user": {
                        "login": "fictional-bot[bot]" if data.get("bot") else "fictional-dev",
                        "type": "Bot" if data.get("bot") else "User",
                    },
                }
            )
        if data.get("connected"):
            events.append({"id": 204, "event": "connected", "created_at": STAMP})
        if state := data.get("pull"):
            source = {
                "number": 2,
                "repository_url": (
                    f"{API}/repos/example/other" if state == "external" else API + self.root
                ),
                "pull_request": {"merged_at": STAMP if state == "merged" else None},
            }
            if state != "unknown":
                source["state"] = "open" if state == "external" else state
            if state == "merged":
                source["state"] = "closed"
            events.append(
                {
                    "id": 205,
                    "event": "cross-referenced",
                    "created_at": STAMP,
                    "source": {"issue": source},
                }
            )
        return events

    def respond(self, request):
        self.request_count += 1
        if (
            request.method != "GET"
            or request.url.host != "api.github.com"
            or not request.url.path.startswith(self.root)
            or "Authorization" in request.headers
        ):
            raise AssertionError("The benchmark permits only unauthenticated fixture reads.")
        docs = {"CONTRIBUTING.md": self.guide}
        if self.policy is not None:
            docs["AI_POLICY.md"] = self.policy
        entries = []
        blobs = {}
        for name, value in docs.items():
            body = value.encode()
            digest = sha256(body).hexdigest()[:40]
            entries.append(
                {
                    "type": "blob",
                    "mode": "100644",
                    "sha": digest,
                    "path": name,
                    "size": len(body),
                }
            )
            blobs[digest] = (
                None
                if name == "AI_POLICY.md" and self.data.get("unread_policy")
                else {
                    "encoding": "base64",
                    "content": base64.b64encode(body).decode("ascii"),
                }
            )

        route = request.url.path.removeprefix(self.root)
        if route == "":
            value = {
                "full_name": self.repo,
                "visibility": "public",
                "private": False,
                "default_branch": "main",
                "language": "Python",
                "license": {"spdx_id": "MIT"},
            }
        elif route == "/git/trees/main":
            value = {"truncated": self.data.get("truncated_tree", False), "tree": entries}
        elif route.startswith("/git/blobs/"):
            value = blobs[route.rsplit("/", 1)[-1]]
            if value is None:
                return httpx.Response(404)
        elif route == "/issues/1":
            value = {
                "number": 1,
                "state": self.data.get("issue_state", "open"),
                "title": "Fix the fictional preview",
                "updated_at": STAMP,
                "assignees": [{"login": "fictional-assignee"}] if self.data.get("assignee") else [],
                "labels": [{"name": label} for label in self.data.get("labels", ["help wanted"])],
                "comments": int("comment" in self.data),
                "body": self.body,
            }
        elif route == "/issues/1/timeline":
            if self.data.get("timeline_failure"):
                return httpx.Response(403, json={"message": "Fixture timeline unavailable"})
            value = self.timeline()
        else:
            raise AssertionError(f"Unexpected fixture route: {route}")
        return httpx.Response(200, json=value)

    @contextmanager
    def connect(self, request_budget=DEFAULT_REQUEST_BUDGET):
        with httpx.Client(
            base_url=API,
            transport=httpx.MockTransport(self.respond),
            trust_env=False,
        ) as client:
            yield GitHub(client, request_budget=request_budget)


def run_command(db, *args):
    result = CliRunner().invoke(cli.app, ["--db", str(db), *args])
    if result.exit_code not in (0, 1):
        raise RuntimeError(f"Unexpected CLI runner exit {result.exit_code}.") from result.exception
    if result.exit_code == 1 and not result.output.strip().startswith("Error:"):
        raise RuntimeError("Unexpected CLI failure in the fixture.") from result.exception
    return result


def analyze(db, key):
    result = run_command(db, "analyze", key)
    return (
        (json.loads(result.stdout), None)
        if result.exit_code == 0
        else (None, result.output.strip())
    )


def gate(db, key, record, target):
    args = ["prepare", key, "--out", str(target)]
    if record is not None:
        args.extend(
            [
                "--policy-reviewed",
                "--policy-revision",
                record["rules"]["revision"],
                "--availability-reviewed",
                "--availability-revision",
                record["availability_revision"],
            ]
        )
    result = run_command(db, *args)
    created = target.exists()
    if created != (result.exit_code == 0):
        raise RuntimeError("Handoff status and output file disagree.")
    if created:
        packet = json.loads(target.read_text(encoding="utf-8"))
        if packet["policy_revision"] != record["rules"]["revision"] or (
            packet["availability_revision"] != record["availability_revision"]
        ):
            raise RuntimeError("The packet does not match the supplied evidence revisions.")
    return created, result.output.strip()


def classify(record):
    # This intentionally combines only the evidence the current CLI produces.
    # Presence of AI permission does NOT imply human invitation or authority.
    if record is None:
        return UNKNOWN
    if (
        record["availability"] in {"closed", "occupied", "unavailable"}
        or record["rules"]["ai"] == "prohibited"
    ):
        return BLOCK
    if record["availability"] == "check discussion" or record["rules"]["ai"] != "permitted":
        return REVIEW
    return CLEAR


def run_case(case, directory):
    fixture = Fixture(case["id"], case["input"])
    base = directory / case["id"]
    base.mkdir()
    db = base / "fixture.sqlite3"
    with patch.object(cli, "connect", fixture.connect):
        record, failed = analyze(db, fixture.key)
        no_review_packet, no_review = gate(db, fixture.key, None, base / "unreviewed.json")
        if record is None:
            reviewed_packet, reviewed = None, "No observation to confirm."
        else:
            # A synthetic forced confirmation tests the guard's mechanical boundary.
            # It does not indicate that the fictional contributor is allowed to proceed.
            reviewed_packet, reviewed = gate(db, fixture.key, record, base / "simulated.json")
    return {
        "id": case["id"],
        "group": case["group"],
        "expected": case["expected"],
        "observed": classify(record),
        "oracle_participation": case["participation"],
        "oracle_reason": case["reason"],
        "availability": record["availability"] if record else None,
        "ai": record["rules"]["ai"] if record else None,
        "coverage_limited": record["rules"]["coverage_limited"] if record else None,
        "analyze_failure": failed,
        "packet_without_review": no_review_packet,
        "without_review_evidence": no_review,
        "packet_with_simulated_review": reviewed_packet,
        "with_simulated_review_evidence": reviewed,
    }


def run_revision_check(kind, directory):
    fixture = Fixture(f"revision-{kind}", {})
    base = directory / kind
    base.mkdir()
    db = base / "fixture.sqlite3"
    with patch.object(cli, "connect", fixture.connect):
        record, _ = analyze(db, fixture.key)
        if kind == "policy":
            fixture.policy = "AI-assisted contributions are welcome."
        else:
            fixture.body = "Steps to reproduce: resize the fictional preview before opening."
        fresh, _ = analyze(db, fixture.key)
        before, after = classify(record), classify(fresh)
        stale_packet, stale_reason = gate(db, fixture.key, record, base / "stale.json")
        fresh_packet, _ = gate(db, fixture.key, fresh, base / "fresh.json")
    return {
        "changed": kind,
        "classification_before": before,
        "classification_after": after,
        "old_revision_refused": not stale_packet,
        "fresh_revisions_produce_packet": fresh_packet,
        "old_revision_evidence": stale_reason,
        "passed": (
            before == after == CLEAR
            and not stale_packet
            and fresh_packet
            and "changed" in stale_reason
        ),
    }


def summarize(cases, checks):
    scored = [c for c in cases if c["expected"] != UNKNOWN]
    oracle_blocks = [c for c in scored if c["expected"] == BLOCK]
    return {
        "fixture_sha256": ORACLE_SHA256,
        "total_cases": len(cases),
        "scored_cases": len(scored),
        "exact_matches": sum(c["expected"] == c["observed"] for c in scored),
        "oracle_categories": dict(Counter(c["expected"] for c in cases)),
        "observed_categories": dict(Counter(c["observed"] for c in cases)),
        "confusion": {
            expected: dict(Counter(c["observed"] for c in scored if c["expected"] == expected))
            for expected in (BLOCK, REVIEW, CLEAR)
        },
        "matches_by_group": {
            group: {
                "matched": sum(
                    c["expected"] == c["observed"] for c in scored if c["group"] == group
                ),
                "scored": sum(c["group"] == group for c in scored),
            }
            for group in sorted({c["group"] for c in scored})
        },
        "packets_without_review": sum(c["packet_without_review"] for c in cases),
        "oracle_hard_blocks": len(oracle_blocks),
        "oracle_hard_blocks_with_packet_after_simulation": [
            c["id"] for c in oracle_blocks if c["packet_with_simulated_review"]
        ],
        "observed_hard_blocks_with_packet_after_simulation": [
            c["id"] for c in scored if c["observed"] == BLOCK and c["packet_with_simulated_review"]
        ],
        "revision_checks": checks,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Print a detailed JSON report.")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit 1 on any scored oracle mismatch; UNKNOWN cases are reported separately.",
    )
    args = parser.parse_args()
    with TemporaryDirectory(prefix="oss-triage-bench-") as directory:
        temp = Path(directory)
        cases = [run_case(case, temp) for case in oracle()]
        checks = [run_revision_check(kind, temp) for kind in ("policy", "availability")]
    summary = summarize(cases, checks)
    if args.json:
        print(json.dumps({"summary": summary, "cases": cases}, indent=2, ensure_ascii=True))
    else:
        print(f"Frozen oracle SHA-256: {ORACLE_SHA256}")
        print(
            f"Matched {summary['exact_matches']}/{summary['scored_cases']} scored cases; "
            f"{summary['total_cases'] - summary['scored_cases']} limitations reported separately."
        )
        print("Expected vs observed:", json.dumps(summary["confusion"]))
        for case in cases:
            if case["expected"] == UNKNOWN or case["expected"] != case["observed"]:
                print(
                    f"  {case['id']}: {case['expected']} -> {case['observed']} "
                    f"({case['oracle_reason']})"
                )
        print("Packets without human-review flags:", summary["packets_without_review"])
        print(
            "Oracle hard blockers with a packet after simulated flags:",
            summary["oracle_hard_blocks_with_packet_after_simulation"],
        )
        print(
            "Observed hard blockers with a packet after simulated flags:",
            summary["observed_hard_blocks_with_packet_after_simulation"],
        )
        print(
            "Refused stale revisions without a category change:",
            ", ".join(f"{c['changed']}={c['passed']}" for c in checks),
        )
    gate_failure = (
        summary["packets_without_review"]
        or summary["observed_hard_blocks_with_packet_after_simulation"]
        or any(not c["passed"] for c in checks)
    )
    mismatch = summary["exact_matches"] != summary["scored_cases"]
    raise SystemExit(1 if gate_failure or (args.strict and mismatch) else 0)


if __name__ == "__main__":
    main()
