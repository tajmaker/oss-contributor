# oss-contributor

Check whether a GitHub issue is still worth your time, before you write a patch.

`oss` is a read-only command-line tool. For one issue, or a short list from a project you choose, it answers three questions:

- **Is someone already on it?** It looks at assignees, pull requests linked in the timeline, progress labels, comments that sound like a claim, and links to someone's branch.
- **What do the project's rules say?** It reads the contribution guide and the AI policy, quotes the sentences about AI, and notes mentions of a CLA, a DCO and tests.
- **Where does that come from?** The answer names the files and pull requests behind it, so you can read the originals.

It never writes to GitHub, opens a pull request or calls an AI model. A GitHub token is optional.

> **Early version.** It can miss things. Treat it as a first look, and read the project's own pages before you start. See [known limits](#known-limits).

## What you get

This is what `oss analyze` prints in a terminal for an issue in the invented project that comes with the demo. The issue is taken, pull request 12 is why, and the AI policy is quoted:

```text
example/demo-project#7: Correct the example preview

Is it free? Probably not:
  - Open pull request #12 is linked.

AI rules: read them. No full ban was recognized, but one can be missed.
  From AI_POLICY.md:
  - "AI-assisted contributions require human review and disclosure."

Open before you start:
  https://github.com/example/demo-project/issues/7 (0 comments)
  https://github.com/example/demo-project/pull/12
  https://github.com/example/demo-project/blob/HEAD/AI_POLICY.md
  https://github.com/example/demo-project/blob/HEAD/CONTRIBUTING.md

Checked 2026-12-25 13:33 UTC.
Full record: oss inspect 'example/demo-project#7' --json
```

It works the same way on real projects. In December 2026 it reported [axios#11632](https://github.com/axios/axios/issues/11632) as taken and pointed to open pull request [#11633](https://github.com/axios/axios/pull/11633), whose description says it closes that issue. We left the issue alone. [More real cases](https://github.com/tajmaker/oss-contributor/blob/HEAD/docs/real-workflow-cases.md) include ones the tool got wrong at first.

## Try it

You need [uv](https://docs.astral.sh/uv/getting-started/installation/). It downloads Python 3.12 or 3.13 if you have neither.

Look at an issue you were thinking of taking:

```sh
uvx oss-contributor analyze 'OWNER/REPO#123'
```

To keep the tool, install it. The command is then just `oss`:

```sh
uv tool install oss-contributor
oss analyze 'OWNER/REPO#123'
```

Or scan a few recently updated issues in one project:

```sh
oss scan --repo OWNER/REPO --limit 3
oss list
```

What it finds is kept in a folder named `.oss` in the current directory. Git ignores that folder, so it does not end up in your commits. Set `OSS_DB` to a file path to keep one database elsewhere.

Without a token GitHub allows 60 requests an hour, and one `analyze` can use a few dozen on a large project. For more, set `GITHUB_TOKEN` to a read-only token.

If the issue is assigned to you, say who you are, or it is reported as `occupied`:

```sh
oss --login YOUR_LOGIN analyze 'OWNER/REPO#123'
```

To see it work without touching GitHub, run the demo from the source:

```sh
git clone https://github.com/tajmaker/oss-contributor.git
cd oss-contributor
uv run --locked python examples/offline_demo.py
```

## Reading the answer

In a terminal, `analyze` and `inspect` print the short answer:

- **Is it free?** `Probably not` means that an open pull request is linked or someone is assigned. `Unclear` means that something needs a human look, such as a merged pull request or a comment that sounds like a claim. `No sign that it is taken` is not permission.
- **AI rules** has up to three sentences from the project's files, the strictest first. The line above them says whether a ban was found, some AI use is refused, or the project accepts AI use with conditions. A ban in unusual words can come out as `some AI use is refused`, so read the file.
- **Open before you start** lists the originals, including the policy links the tool did not read.

With `--json`, or when the output goes to a pipe or a file, you get the full record instead. Use `--text` to force the short answer, for example in a terminal that Python does not recognize, such as some Git Bash windows. These are the main fields of the record:

| Field | What it tells you |
| --- | --- |
| `availability` | `occupied`: an open pull request is linked, or someone is assigned. `check discussion`: something needs a human look, such as a merged pull request or a comment that sounds like a claim. `no conflict found`: nothing was detected, which is not permission. |
| `linked_pulls` | The pull requests linked in the timeline, with their state. |
| `rules.ai` | `prohibited`: a clear ban was found. `review`: the tool is not sure, read the rules yourself. `unknown`: nothing about AI was found. `permitted` is rare and needs a one-line policy that says so. |
| `rules.ai_quotes` | Up to eight sentences about AI from the project's files: bans, then the strictest other limits. |
| `rules.participation_signal` | `prohibited` if the guide clearly refuses outside pull requests. |
| `rules.files_error` | Why the project's files could not be read. Then its rules are not known, so run the command again. |
| `rules.files`, `rules.unchecked_links` | The files it read, and the policy links it did not. Open both yourself. |

`score` only sorts a list. It says nothing about whether a patch would be accepted. All commands and signals are described in the [reference](https://github.com/tajmaker/oss-contributor/blob/HEAD/docs/reference.md).

## Before you write the patch

This step is optional. `oss review-template` creates a form that you fill in yourself: what is wrong, how you plan to fix it, which test will prove it, and why your use of AI fits the project's rules. `oss prepare` then checks GitHub again. It refuses if the issue is taken, if the project bans AI, or if the issue or the rules changed after you started the form.

The form records your own reasoning. It does not mean that a maintainer agreed. See [the review file](https://github.com/tajmaker/oss-contributor/blob/HEAD/docs/reference.md#the-review-file-and-optional-handoff).

## Known limits

- A pull request that never appeared in the issue's timeline is invisible to the tool.
- An open pull request that only mentions the issue still makes it `occupied`.
- Many AI bans are not recognized as bans. They come out as `review`, usually with the sentence quoted among the first. So `review` can mean a ban: read the quotes and the file.
- A ban and its exception are not connected when they stand in different sentences.
- Rules on other websites are not read. The links it notices are listed in `rules.unchecked_links`.
- CI runs on Linux and Windows. macOS is not tested.

The [benchmark notes](https://github.com/tajmaker/oss-contributor/blob/HEAD/docs/benchmark-method.md) list the invented cases it is checked on, including the ones it gets wrong.

## AI rules of other projects

[What open source projects say about AI in contributions](https://github.com/tajmaker/oss-contributor/blob/HEAD/docs/ai-policies.md) is a table you can use without the tool. Each row quotes a project's own rule and links to the exact line. It was collected by reading the files, not with `oss`.

## Similar tools

[taken?](https://github.com/RogueAlg0/taken) gives a quick GO, TAKEN or CAUTION verdict, installs from PyPI and works as an MCP server. [pr-preflight](https://github.com/DipPansuriya/pr-preflight) reads a project's contribution rules and checks your branch against them. If you want a one-line answer or a check before you submit, start there. This project keeps what it found in a local database and asks you to write down your reasoning before you begin.

## How it was built

AI agents wrote most of the code and documentation under the direction of [the maintainer](https://github.com/tajmaker). The commits say so.

## Help and contributing

Report wrong or missing signals in [Issues](https://github.com/tajmaker/oss-contributor/issues), with a link to the public issue you checked. Leave out tokens and private data. See also [CONTRIBUTING.md](https://github.com/tajmaker/oss-contributor/blob/HEAD/CONTRIBUTING.md), [SECURITY.md](https://github.com/tajmaker/oss-contributor/blob/HEAD/SECURITY.md), the [design notes](https://github.com/tajmaker/oss-contributor/blob/HEAD/docs/design.md), the [roadmap](https://github.com/tajmaker/oss-contributor/blob/HEAD/docs/roadmap.md) and the [changelog](https://github.com/tajmaker/oss-contributor/blob/HEAD/CHANGELOG.md).

[MIT](https://github.com/tajmaker/oss-contributor/blob/HEAD/LICENSE)
