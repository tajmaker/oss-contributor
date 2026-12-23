import base64
import json

import httpx
from conftest import KEY, ROOT

OWNER = "/repos/example/.github"


def response(data):
    return httpx.Response(200, json=data)


def owner_defaults(upstream, entries):
    upstream.extra_routes[OWNER] = response(upstream.metadata)
    upstream.extra_routes[OWNER + "/git/trees/main"] = response(
        {"tree": entries, "truncated": False}
    )


def guide(path, sha="a" * 40):
    return {"path": path, "type": "blob", "mode": "100644", "sha": sha, "size": 100}


def read_rules(run):
    return json.loads(run("analyze", KEY))["rules"]


def test_scoped_policy_cannot_grant_project_wide_permission(upstream, run):
    upstream.files["examples/AI_POLICY.md"] = "AI tools are permitted."
    assert read_rules(run)["ai"] == "review"


def test_local_guide_wins_without_owner_requests(upstream, run):
    upstream.files.update({"docs/Contributing.md": "docs", "contributing.rst": "root"})
    rules = read_rules(run)
    assert rules["contribution_guide"] == ".github/CONTRIBUTING.md"
    assert rules["owner_default_status"] == "not-needed"
    assert not any(req.url.path.startswith(OWNER) for req in upstream.requests)


def test_public_owner_guide_is_read_and_bound_to_review(upstream, run):
    del upstream.files[".github/CONTRIBUTING.md"]
    owner_defaults(
        upstream, [guide("CONTRIBUTING.md", "b" * 40), guide(".github/contributing.rst")]
    )
    target = OWNER + "/git/blobs/" + "a" * 40
    url = "https://github.com/example/.github/blob/main/.github/contributing.rst"

    def set_text(contents):
        upstream.extra_routes[target] = response(
            {
                "encoding": "base64",
                "content": base64.b64encode(contents).decode(),
            }
        )

    set_text(b"AI-generated contributions are prohibited.")
    rules = read_rules(run)
    assert rules["ai"] == "prohibited"
    assert rules["contribution_guide"] == url and rules["owner_default_status"] == "found"
    assert url in rules["document_digests"]
    assert [req.url.path for req in upstream.requests if req.url.path.startswith(OWNER)] == [
        OWNER,
        OWNER + "/git/trees/main",
        target,
    ]
    set_text(b"Human authors must check discussion first.")
    assert read_rules(run)["revision"] != rules["revision"]


def test_inaccessible_account_defaults_are_not_permission(upstream, run):
    del upstream.files[".github/CONTRIBUTING.md"]
    upstream.files["AI_POLICY.md"] = "AI tools are permitted."
    upstream.extra_routes[OWNER] = response({"visibility": "private", "private": True})
    rules = read_rules(run)
    assert rules["owner_default_status"] == "unverified"
    assert rules["contribution_guide"] is None and rules["coverage_limited"]
    assert rules["ai"] == "review"
    assert [req.url.path for req in upstream.requests if req.url.path.startswith(OWNER)] == [OWNER]


def test_fingerprint_covers_unread_and_omitted_policy_objects(upstream, run, monkeypatch):
    monkeypatch.setattr("oss_contributor.policies.MAX_POLICY_FILES", 1)
    path = ROOT + "/git/trees/main"
    document = guide("AGENTS.md")
    omitted = guide("README.md", "b" * 40)
    for sha in ["a", "c"]:
        upstream.extra_routes[ROOT + "/git/blobs/" + sha * 40] = httpx.Response(404)

    def revision():
        upstream.extra_routes[path] = response({"tree": [document, omitted], "truncated": False})
        rules = read_rules(run)
        assert rules["coverage_limited"]
        return rules["revision"]

    original = revision()
    document["sha"] = "c" * 40
    changed_object = revision()
    assert changed_object != original
    omitted["sha"] = "d" * 40
    assert revision() != changed_object


def test_license_change_invalidates_policy_revision_without_changing_docs(upstream, run):
    previous = read_rules(run)
    upstream.metadata["license"] = {"spdx_id": "NOASSERTION"}
    current = read_rules(run)
    assert current["document_digests"] == previous["document_digests"]
    assert current["revision"] != previous["revision"]
