import base64
import hashlib
import json

import httpx
import pytest
from conftest import KEY, ROOT


def blob(upstream, path, mode, text, repo=ROOT):
    raw = text.encode() if isinstance(text, str) else text
    sha = hashlib.sha1(f"blob {len(raw)}\0".encode() + raw, usedforsecurity=False).hexdigest()
    upstream.extra_routes[f"{repo}/git/blobs/{sha}"] = httpx.Response(
        200,
        json={
            "encoding": "base64",
            "size": len(raw),
            "sha": sha,
            "content": base64.b64encode(raw).decode(),
        },
    )
    return {"path": path, "mode": mode, "type": "blob", "sha": sha, "size": len(raw)}


def directory(path):
    return {"path": path, "mode": "040000", "type": "tree", "sha": "c" * 40}


def tree(upstream, entries, sha="a" * 40, truncated=False, repo=ROOT):
    upstream.extra_routes[repo + "/git/trees/main"] = httpx.Response(
        200, json={"tree": entries, "truncated": truncated, "sha": sha}
    )


def rules(run):
    return json.loads(run("analyze", KEY))["rules"]


@pytest.mark.parametrize("change", ["pointer", "target", "hard-ban"])
def test_changed_selected_guide_invalidates_previous_review(upstream, run, reviewed_file, change):
    alias = blob(upstream, "CONTRIBUTING.md", "120000", "docs/handbook-a.md")
    target = blob(upstream, "docs/handbook-a.md", "100644", "AI tools are permitted.")
    tree(upstream, [directory("docs"), alias, target])
    original = json.loads(run("analyze", KEY))
    review = reviewed_file(original)
    assert (
        json.loads(run("prepare", KEY, *review))["policy_revision"] == original["rules"]["revision"]
    )
    path = "docs/handbook-b.md" if change == "pointer" else "docs/handbook-a.md"
    alias = blob(upstream, "CONTRIBUTING.md", "120000", path)
    text = (
        "We do not accept external pull requests."
        if change == "hard-ban"
        else "AI-assisted contributions are permitted."
    )
    target = blob(upstream, path, "100644", text)
    tree(upstream, [directory("docs"), alias, target], sha="b" * 40)
    updated = rules(run)
    assert updated["revision"] != original["rules"]["revision"]
    if change == "hard-ban":
        assert updated["participation_signal"] == "prohibited"
        assert "prohibits external submissions" in run("prepare", KEY, *review, ok=False)
    else:
        assert original["rules"]["ai"] == updated["ai"] == "review"
        assert (
            original["rules"]["participation_signal"]
            == updated["participation_signal"]
            == "unknown"
        )
        assert "revision changed" in run("prepare", KEY, *review, ok=False)


def test_selected_alias_wins_lower_regular_guide(upstream, run):
    alias = blob(upstream, ".github/CONTRIBUTING.md", "120000", "../docs/handbook.md")
    dest = blob(upstream, "docs/handbook.md", "100644", "We do not accept external pull requests.")
    entries = [
        directory(".github"),
        directory("docs"),
        alias,
        dest,
        blob(upstream, "CONTRIBUTING.md", "100644", "Welcome."),
    ]
    tree(upstream, entries)
    result = rules(run)
    assert result["contribution_guide"] == ".github/CONTRIBUTING.md"
    assert result["guide_symlink"] == {
        "status": "resolved",
        "alias_sha": alias["sha"],
        "target_path": "docs/handbook.md",
        "target_sha": dest["sha"],
        "target_mode": "100644",
        "tree_sha": None,
    }
    assert result["participation_signal"] == "prohibited"
    assert result["participation_sources"] == ["docs/handbook.md"]
    assert "docs/handbook.md" in result["document_digests"]
    assert not result["coverage_limited"]
    tree(upstream, entries + [blob(upstream, "unrelated.txt", "100644", "New.")], sha="b" * 40)
    assert rules(run)["revision"] == result["revision"]


def test_pydantic_like_conditional_guide_not_blanket_ban(upstream, run):
    alias = blob(upstream, "CONTRIBUTING.md", "120000", "docs/contributing.md")
    target = blob(
        upstream,
        "docs/contributing.md",
        "100644",
        "Pydantic does *not* accept contributions from external developers, apart from trivial fixes.\n\n"
        "## Pull Requests\n\nAny pull request fixing an existing issue without being assigned first will be automatically closed.",
    )
    tree(upstream, [directory("docs"), alias, target])
    result = rules(run)
    assert result["guide_symlink"]["status"] == "resolved"
    assert result["participation_signal"] == "review"
    assert result["ai"] != "permitted"
    assert result["participation_sources"] == ["docs/contributing.md"]
    assert (
        sum(req.url.path.endswith("/git/blobs/" + target["sha"]) for req in upstream.requests) == 1
    )


@pytest.mark.parametrize("owner", [False, True])
def test_relative_policy_pointer_from_physical_target(upstream, run, owner):
    repo = "/repos/example/.github" if owner else ROOT
    if owner:
        tree(upstream, [])
        upstream.extra_routes[repo] = httpx.Response(200, json=upstream.metadata)
    entries = [
        directory("docs"),
        blob(upstream, "CONTRIBUTING.md", "120000", "docs/handbook.md", repo),
        blob(upstream, "docs/handbook.md", "100644", "See our [AI policy](AI_POLICY.md).", repo),
    ]
    if owner:
        upstream.extra_routes[repo + "/contents/docs/AI_POLICY.md"] = httpx.Response(
            200,
            json={
                "encoding": "base64",
                "content": base64.b64encode(b"No AI-generated contributions.").decode(),
            },
        )
    else:
        entries.append(
            blob(upstream, "docs/AI_POLICY.md", "100644", "No AI-generated contributions.")
        )
    tree(upstream, entries, repo=repo)
    result = rules(run)
    assert result["ai"] == "prohibited"
    prefix = "https://github.com/example/.github" if owner else "https://github.com/example/project"
    assert result["policy_links"] == [prefix + "/blob/main/docs/AI_POLICY.md"]
    assert not result["unchecked_links"]


@pytest.mark.parametrize(
    "target",
    [
        "../escape.md",
        "/etc/file",
        "https://github.com/a/b",
        "C:\\Windows\\file",
        "docs/other/../handbook.md",
        "docs//handbook.md",
        "docs/handbook.md\n",
        b"docs/\xff",
        b"x" * 4097,
        "docs/\u0085handbook.md",
    ],
)
def test_invalid_target_never_fetches_target_or_owner(upstream, run, target):
    alias = blob(upstream, "CONTRIBUTING.md", "120000", target)
    dest = blob(upstream, "docs/handbook.md", "100644", "Welcome.")
    tree(upstream, [directory("docs"), alias, dest])
    result = rules(run)
    assert result["guide_symlink"]["status"] == "unresolved"
    assert result["guide_symlink"]["tree_sha"] == "a" * 40
    assert result["coverage_limited"] and result["ai"] == "review"
    assert result["unread_files"] == ["CONTRIBUTING.md"]
    assert not any(req.url.path.endswith(dest["sha"]) for req in upstream.requests)
    assert all(req.url.path.startswith(ROOT) for req in upstream.requests)


@pytest.mark.parametrize(
    "kind",
    [
        "missing",
        "chain",
        "loop",
        "tree",
        "submodule",
        "duplicate",
        "symlink-parent",
        "missing-parent",
        "wrong-hash",
        "oversize",
        "truncated",
    ],
)
def test_unresolved_target_and_noncanonical_tree_paths(upstream, run, kind):
    dest = blob(upstream, "docs/handbook.md", "100644", "Welcome.")
    alias = blob(upstream, "CONTRIBUTING.md", "120000", "docs/handbook.md")
    entries = [directory("docs"), alias, dest]
    if kind == "missing":
        entries.pop()
    elif kind == "chain":
        dest = blob(upstream, "docs/handbook.md", "120000", "other.md")
        entries[-1] = dest
    elif kind == "loop":
        entries[1] = blob(upstream, "CONTRIBUTING.md", "120000", "CONTRIBUTING.md")
    elif kind == "tree":
        entries[-1] = directory("docs/handbook.md")
    elif kind == "submodule":
        entries[-1] = dict(dest, mode="160000", type="commit")
    elif kind == "duplicate":
        entries.append(dict(dest))
    elif kind == "symlink-parent":
        entries[0] = blob(upstream, "docs", "120000", "elsewhere")
    elif kind == "missing-parent":
        entries.pop(0)
    elif kind == "wrong-hash":
        upstream.extra_routes[f"{ROOT}/git/blobs/{dest['sha']}"] = httpx.Response(
            200, json={"encoding": "base64", "content": base64.b64encode(b"Changed.").decode()}
        )
    elif kind == "oversize":
        dest["size"] = 500_001
    tree(upstream, entries, truncated=kind == "truncated")
    result = rules(run)
    assert result["guide_symlink"]["status"] == "unresolved"
    assert result["coverage_limited"]
    assert result["guide_symlink"]["tree_sha"] == "a" * 40
    if kind != "wrong-hash":
        assert not any(req.url.path.endswith(dest["sha"]) for req in upstream.requests)
    assert all(req.url.path.startswith(ROOT) for req in upstream.requests)


def test_unresolved_without_tree_identity_cannot_prepare(upstream, run):
    alias = blob(upstream, "CONTRIBUTING.md", "120000", "missing.md")
    tree(upstream, [alias], sha=None)
    result = rules(run)
    assert not result["revision"]
    assert result["coverage_limited"]
    assert "no revision" in run("review-template", KEY, ok=False)
    assert not any("/git/blobs/" in req.url.path for req in upstream.requests)


def test_unresolved_revision_binds_tree_and_no_lower_fallback(upstream, run):
    entries = [
        directory(".github"),
        blob(upstream, ".github/CONTRIBUTING.md", "120000", "missing.md"),
        blob(upstream, "CONTRIBUTING.md", "100644", "Welcome."),
    ]
    tree(upstream, entries)
    first = rules(run)
    tree(upstream, entries, sha="b" * 40)
    second = rules(run)
    assert first["revision"] != second["revision"]
    assert second["contribution_guide"] == ".github/CONTRIBUTING.md"
    assert second["owner_default_status"] == "not-needed"
    assert second["coverage_limited"]


@pytest.mark.parametrize("resolved", [True, False])
def test_inherited_owner_alias(upstream, run, resolved):
    owner = "/repos/example/.github"
    tree(upstream, [])
    upstream.extra_routes[owner] = httpx.Response(200, json=upstream.metadata)
    alias = blob(upstream, ".github/CONTRIBUTING.md", "120000", "../docs/handbook.md", owner)
    entries = [directory(".github"), directory("docs"), alias]
    if resolved:
        entries.append(
            blob(upstream, "docs/handbook.md", "100644", "No AI-generated contributions.", owner)
        )
    tree(upstream, entries, repo=owner)
    first = rules(run)
    assert first["guide_symlink"]["status"] == ("resolved" if resolved else "unresolved")
    assert first["owner_default_status"] == ("found" if resolved else "unverified")
    assert (
        first["contribution_guide"]
        == "https://github.com/example/.github/blob/main/.github/CONTRIBUTING.md"
    )
    assert first["coverage_limited"] is not resolved
    if resolved:
        assert first["ai"] == "prohibited"
        assert first["ai_sources"] == [
            "https://github.com/example/.github/blob/main/docs/handbook.md"
        ]
        assert sum(req.url.path.startswith(owner + "/git/blobs/") for req in upstream.requests) == 2
    tree(upstream, entries, repo=owner, sha="b" * 40)
    second = rules(run)
    assert (first["revision"] == second["revision"]) is resolved


@pytest.mark.parametrize("resolved", [True, False])
def test_link_to_selected_alias_does_not_refetch_contents(upstream, run, resolved):
    alias = blob(upstream, "CONTRIBUTING.md", "120000", "docs/handbook.md")
    readme = blob(
        upstream,
        "README.md",
        "100644",
        "[Contribution guide](/CONTRIBUTING.md)\n"
        "[Contribution guide](https://raw.githubusercontent.com/example/project/main/CONTRIBUTING.md)",
    )
    entries = [directory("docs"), alias, readme]
    if resolved:
        entries.append(blob(upstream, "docs/handbook.md", "100644", "Welcome."))
    tree(upstream, entries)
    result = rules(run)
    assert result["guide_symlink"]["status"] == ("resolved" if resolved else "unresolved")
    assert not any("/contents/" in req.url.path for req in upstream.requests)
    assert bool(result["unchecked_links"]) is not resolved


def test_selected_guide_budget_does_not_exceed_file_cap(upstream, run, monkeypatch):
    monkeypatch.setattr("oss_contributor.policies.MAX_POLICY_FILES", 1)
    alias = blob(upstream, "CONTRIBUTING.md", "120000", "handbook.md")
    dest = blob(upstream, "handbook.md", "100644", "No AI-generated contributions.")
    tree(upstream, [alias, dest])
    result = rules(run)
    assert result["guide_symlink"]["status"] == "unresolved"
    assert sum("/git/blobs/" in req.url.path for req in upstream.requests) == 1


def test_duplicate_selected_alias_binds_tree_without_fallback(upstream, run):
    entries = [
        directory(".github"),
        blob(upstream, ".github/CONTRIBUTING.md", "120000", "a.md"),
        blob(upstream, ".github/contributing.md", "120000", "b.md"),
        blob(upstream, "CONTRIBUTING.md", "100644", "Welcome."),
    ]
    tree(upstream, entries)
    result = rules(run)
    assert result["guide_symlink"]["status"] == "unresolved"
    assert result["guide_symlink"]["tree_sha"] == "a" * 40
    assert result["contribution_guide"] is None
    assert result["coverage_limited"]
    assert all(req.url.path.startswith(ROOT) for req in upstream.requests)


def test_literal_percent_path_is_not_url_decoded(upstream, run):
    alias = blob(upstream, "CONTRIBUTING.md", "120000", "docs/%2e%2e/handbook.md")
    dest = blob(upstream, "docs/%2e%2e/handbook.md", "100644", "No AI-generated contributions.")
    tree(upstream, [directory("docs"), directory("docs/%2e%2e"), alias, dest])
    result = rules(run)
    assert result["guide_symlink"]["status"] == "resolved"
    assert result["guide_symlink"]["target_path"] == "docs/%2e%2e/handbook.md"
    assert result["ai"] == "prohibited"


def test_owner_raw_effective_guide_reuses_pinned_blob(upstream, run):
    owner = "/repos/example/.github"
    raw_url = "https://raw.githubusercontent.com/example/.github/main/docs/handbook.md"
    readme = blob(upstream, "README.md", "100644", f"[Contribution guide]({raw_url})")
    tree(upstream, [readme])
    upstream.extra_routes[owner] = httpx.Response(200, json=upstream.metadata)
    alias = blob(upstream, "CONTRIBUTING.md", "120000", "docs/handbook.md", owner)
    dest = blob(
        upstream, "docs/handbook.md", "100644", "We do not accept external pull requests.", owner
    )
    tree(upstream, [directory("docs"), alias, dest], repo=owner)
    upstream.extra_routes[owner + "/contents/docs/handbook.md"] = httpx.Response(
        200,
        json={
            "encoding": "base64",
            "content": base64.b64encode(b"Changed after the tree was fetched.").decode(),
        },
    )
    result = rules(run)
    assert result["guide_symlink"]["status"] == "resolved"
    assert result["participation_signal"] == "prohibited"
    assert (
        result["document_digests"][raw_url]
        == hashlib.sha256(b"We do not accept external pull requests.").hexdigest()
    )
    assert not any(
        req.url.path == owner + "/contents/docs/handbook.md" for req in upstream.requests
    )


def test_incomplete_owner_trees_bind_revision_without_observed_alias(upstream, run, reviewed_file):
    owner = "/repos/example/.github"
    tree(upstream, [])
    upstream.extra_routes[owner] = httpx.Response(200, json=upstream.metadata)
    tree(upstream, [], sha="a" * 40, truncated=True, repo=owner)
    original = json.loads(run("analyze", KEY))
    review = reviewed_file(original)
    assert (
        json.loads(run("prepare", KEY, *review))["policy_revision"] == original["rules"]["revision"]
    )
    tree(upstream, [], sha="b" * 40, truncated=True, repo=owner)
    updated = rules(run)
    assert updated["guide_symlink"] is None
    assert updated["revision"] != original["rules"]["revision"]
    assert "revision changed" in run("prepare", KEY, *review, ok=False)


def test_incomplete_owner_tree_without_sha_cannot_prepare(upstream, run):
    owner = "/repos/example/.github"
    tree(upstream, [])
    upstream.extra_routes[owner] = httpx.Response(200, json=upstream.metadata)
    tree(upstream, [], sha=None, truncated=True, repo=owner)
    result = rules(run)
    assert result["guide_symlink"] is None
    assert result["coverage_limited"]
    assert not result["revision"]
    assert "no revision" in run("review-template", KEY, ok=False)


def test_malformed_owner_tree_is_not_treated_as_missing_owner(upstream, run):
    owner = "/repos/example/.github"
    tree(upstream, [])
    # No public owner repository: an ordinary manual-coverage gap.
    upstream.extra_routes[owner] = httpx.Response(404, json={"message": "Not Found"})
    absent = rules(run)
    assert absent["coverage_limited"] and absent["revision"]
    upstream.extra_routes[owner] = httpx.Response(200, json=upstream.metadata)
    upstream.extra_routes[owner + "/git/trees/main"] = httpx.Response(
        200, json={"tree": None, "truncated": False, "sha": "a" * 40}
    )
    malformed = rules(run)
    assert malformed["coverage_limited"] and not malformed["revision"]
    assert malformed["guide_symlink"] is None
