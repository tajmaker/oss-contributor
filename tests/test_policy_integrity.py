import base64
import json

import httpx
import pytest
from conftest import KEY, ROOT

from oss_contributor import policies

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


@pytest.mark.parametrize(
    "text",
    [
        "> AI-assisted contributions are prohibited.",
        "```\nAI-assisted contributions are prohibited.\n```",
        "~~~text\nAI-assisted contributions are prohibited.\n~~~",
        "    AI-assisted contributions are prohibited.",
        "-     AI-assisted contributions are prohibited.",
        "*     AI tools are permitted.",
        "\tAI tools are permitted.",
        "# Tutorial\n\nAI-assisted contributions are prohibited.",
        "For example, another organization writes:\n\nAI-assisted contributions are prohibited.",
        "<!--\nAI-assisted contributions are prohibited.\n-->",
    ],
)
def test_illustrative_or_mixed_ai_text_is_retained_for_review(upstream, run, text):
    upstream.files["AI_POLICY.md"] = text
    rules = read_rules(run)
    assert rules["ai"] == "review"
    assert "AI_POLICY.md" in rules["ai_sources"]
    assert "AI_POLICY.md" in rules["document_digests"]


@pytest.mark.parametrize("separator", [" ", "\n"])
def test_known_declarations_preserve_independent_and_narrow_bans(upstream, run, separator):
    upstream.files[".github/CONTRIBUTING.md"] = separator.join(
        [
            "AI tools are permitted.",
            "AI-generated code is prohibited.",
            "We do not accept external pull requests.",
        ]
    )
    rules = read_rules(run)
    assert rules["ai"] == "prohibited"
    assert rules["participation_signal"] == "prohibited"


def test_named_policy_is_an_ai_cue_even_without_matching_prose(upstream, run):
    upstream.files["docs/LLM_POLICY.md"] = "See the rules in the developer portal."
    rules = read_rules(run)
    assert rules["ai"] == "review"
    assert rules["ai_sources"] == ["docs/LLM_POLICY.md"]


@pytest.mark.parametrize(
    ("pointer", "expected"),
    [
        ("See our [AI policy](docs/policies/AI_POLICY.md).", "prohibited"),
        ("[AI policy](docs/policies/AI_POLICY.md)", "prohibited"),
        ("> [AI policy](docs/policies/AI_POLICY.md)", "review"),
        ("-     [AI policy](docs/policies/AI_POLICY.md)", "review"),
        ("```md\n[AI policy](docs/policies/AI_POLICY.md)\n```", "review"),
        ("Example policy: [AI policy](docs/policies/AI_POLICY.md)", "review"),
    ],
)
def test_canonical_pointer_does_not_confuse_examples_with_delegation(
    upstream, run, pointer, expected
):
    path = "docs/policies/AI_POLICY.md"
    upstream.files[path] = "No AI-generated contributions."
    upstream.files[".github/CONTRIBUTING.md"] = pointer.replace("(docs/", "(../docs/")
    rules = read_rules(run)
    assert rules["ai"] == expected
    assert path in rules["ai_sources"]
    assert rules["policy_links"] == [f"https://github.com/example/project/blob/main/{path}"]


@pytest.mark.parametrize("separator", [" ", "\n"])
def test_canonical_external_ban_separate_from_ai_and_review_claim(
    upstream, run, reviewed_file, separator
):
    upstream.files["AI_POLICY.md"] = "AI-assisted contributions are permitted."
    upstream.files[".github/CONTRIBUTING.md"] = (
        f"# Contributing\n\nOnly current maintainers may submit changes.{separator}"
        "Outside patches will be closed."
    )
    record = json.loads(run("analyze", KEY))
    assert record["rules"]["ai"] == "permitted"
    assert record["rules"]["participation_signal"] == "prohibited"
    assert record["rules"]["participation_sources"] == [".github/CONTRIBUTING.md"]
    assert "prohibits external submissions" in run("prepare", KEY, *reviewed_file(record), ok=False)
    assert record["rules"] == json.loads(run("inspect", KEY))["rules"]
    markdown = run("export", "--format", "markdown")
    assert "External PRs" in markdown and "| permitted | prohibited |" in markdown


@pytest.mark.parametrize(
    "text",
    [
        "External contributions are welcome.",
        "External contributions need maintainer approval.",
        "Only current maintainers may submit changes.",
        "Outside contributions are not accepted without prior approval.",
        "> Outside patches will be closed.",
        "```md\nOutside patches will be closed.\n```",
        "# Tutorial\n\nWe do not accept outside patches.",
        "    We do not accept outside patches.",
        "-     We do not accept outside patches.",
    ],
)
def test_external_signal_never_infers_permission_or_bans_from_examples(upstream, run, text):
    upstream.files[".github/CONTRIBUTING.md"] = text
    rules = read_rules(run)
    assert rules["participation_signal"] == "review"
    assert rules["participation_sources"] == [".github/CONTRIBUTING.md"]


def test_noncanonical_external_bans_cannot_veto(upstream, run):
    upstream.files["CONTRIBUTING.md"] = "We do not accept outside patches."
    upstream.files["tools/CONTRIBUTING.md"] = "We do not accept outside patches."
    rules = read_rules(run)
    assert rules["participation_signal"] == "review"
    assert rules["participation_sources"] == [
        ".github/CONTRIBUTING.md",
        "CONTRIBUTING.md",
        "tools/CONTRIBUTING.md",
    ]


def test_readme_slogan_not_treated_as_project_wide_ai_policy(upstream, run):
    upstream.files["README.md"] = "No AI."
    rules = read_rules(run)
    assert rules["ai"] == "review"
    assert rules["ai_sources"] == ["README.md"]


def test_partial_tree_cannot_establish_effective_guide(upstream, run):
    upstream.files[".github/CONTRIBUTING.md"] = "We do not accept outside patches."
    upstream.tree_truncated = True
    rules = read_rules(run)
    assert rules["coverage_limited"] and rules["participation_signal"] == "review"


def test_public_owner_guide_can_veto_external_submissions(upstream, run):
    del upstream.files[".github/CONTRIBUTING.md"]
    owner_defaults(upstream, [guide("CONTRIBUTING.md")])
    upstream.extra_routes[f"{OWNER}/git/blobs/{'a' * 40}"] = response(
        {
            "encoding": "base64",
            "content": base64.b64encode(b"We do not accept external pull requests.").decode(),
        }
    )
    rules = read_rules(run)
    assert rules["participation_signal"] == "prohibited"
    assert rules["participation_sources"] == [rules["contribution_guide"]]


def test_no_scope_evidence_is_unknown(upstream, run):
    del upstream.files[".github/CONTRIBUTING.md"]
    owner_defaults(upstream, [])
    rules = read_rules(run)
    assert rules["participation_signal"] == "unknown"
    assert rules["participation_sources"] == []


def test_generic_guide_not_participation_evidence(upstream, run):
    upstream.files[".github/CONTRIBUTING.md"] = "Run the project tests."
    rules = read_rules(run)
    assert rules["participation_signal"] == "unknown"
    assert rules["participation_sources"] == [".github/CONTRIBUTING.md"]


def test_evaluator_update_invalidates_old_review_even_when_documents_unchanged(
    upstream, run, monkeypatch, reviewed_file
):
    before = json.loads(run("analyze", KEY))
    old = reviewed_file(before)
    assert json.loads(run("prepare", KEY, *old))["participation_signal"] == "unknown"
    monkeypatch.setattr(policies, "POLICY_EVALUATOR_VERSION", policies.POLICY_EVALUATOR_VERSION + 1)
    assert "policy revision changed" in run("prepare", KEY, *old, ok=False)
    after = json.loads(run("analyze", KEY))
    assert before["rules"]["document_digests"] == after["rules"]["document_digests"]
    assert before["availability_revision"] == after["availability_revision"]
    assert before["rules"]["revision"] != after["rules"]["revision"]
