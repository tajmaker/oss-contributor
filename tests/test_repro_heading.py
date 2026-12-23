import json

import pytest
from conftest import KEY

from oss_contributor.analysis import problem_signals

# Condensed public issue axios/axios#11632: the template heading and numbered
# reproduction are retained, not the unrelated prose.
AXIOS = """### Describe the bug

Firefox resolves a navigation-cut request after the response headers arrive.

### To Reproduce

1. Serve 200 headers and delay the response body.
2. Call axios.get("/slow-body").
3. Navigate before the body arrives.

```js
console.log(res.status, JSON.stringify(res.data));
```

### Expected behavior

The request rejects.
"""


@pytest.mark.parametrize(
    "body",
    [
        AXIOS,
        "### To Reproduce\r\n\r\n1. Open the page.",
        "### To Reproduce\n\nOpen the page and click the button.",
        "## TO REPRODUCE: ##\n- Open the app",
        "### To Reproduce\n\n```js\nexample()\n```",
        "### To Reproduce\n> quoted context\nLazy continuation\n\n1. Actual step",
        "### To Reproduce\n- [ ] Open the app",
        "### To Reproduce\n<pre>Quoted template</pre>\n- An actual step",
        "### To Reproduce\n```markdown\nTemplate\n```\n1. Actual step",
    ],
)
def test_named_reproduction_section_with_evidence(body):
    assert problem_signals(body, set()).reproduction_steps_mentioned


@pytest.mark.parametrize(
    "body",
    [
        "Use the instructions to reproduce this case.",
        "### To Reproduce",
        "### To Reproduce\n\n### Expected behavior\nSome result",
        "### To Reproduce\n_No response_",
        "### To Reproduce\nTODO",
        "### To Reproduce\nN/A.",
        "### To Reproduce\nTODO:",
        "### To Reproduce\n_No response_.",
        "### To Reproduce\n<br />",
        "### To Reproduce\n- [x]",
        "<pre>\n### To Reproduce\nClick this button\n</pre>",
        "<code>\n### To Reproduce\nClick this button\n</code>",
        "### To Reproduce\n> quoted instructions\nLazy continuation",
        "### To Reproduce\n```md\n### Example instructions\nClick this button\n```",
        "### To Reproduce\n~~~markdown\n1. Click this button\n~~~",
        "### To Reproduce\n```\n### Example instructions\nClick this button\n```",
        "### To Reproduce\n- N/A",
        "### To Reproduce\n- _No response_",
        "<!--\n### To Reproduce\nOpen the page\n-->",
        "### Description\nTo reproduce, click here",
        "### How to reproduce\nOpen the page",
        "### To Reproduce###\nOpen the page",
        "### To Reproduce in Firefox\nOpen the page",
        "````md\n```\n### To Reproduce\nClick here\n````",
        "### To Reproduce\n<!-- Fill in the procedure. -->",
        "### To Reproduce\n<!-- Fill in\n this procedure.\n-->\nN/A",
        "### To Reproduce\n1.\n-",
        "### To Reproduce\n> quoted instructions",
        "> ### To Reproduce\n> Click this button",
        "```md\n### To Reproduce\nExample text\n```",
        "~~~md\n### To Reproduce\nExample text\n~~~",
        "```md\n### To Reproduce\nExample text",
        "    ### To Reproduce\n    Click me",
        "### To Reproduce\n```js\n\n```",
    ],
)
def test_no_new_reproduction_signal_for_empty_or_incidental_examples(body):
    assert not problem_signals(body, set()).reproduction_steps_mentioned


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("### Steps to Reproduce\n- Open page", True),
        ("Minimal reproduction: example link", True),
        ("A reproducer is attached.", True),
        ("### Link\nhttps://example.org\n### Description\nDocumentation request.", False),
        ("If a bike route relation has a node as a member, IDs overlap.", False),
    ],
)
def test_existing_reproduction_controls(body, expected):
    assert problem_signals(body, set()).reproduction_steps_mentioned is expected


def test_axios_heading_increases_only_reproducibility_score(upstream, run):
    upstream.raw["body"] = AXIOS
    record = json.loads(run("analyze", KEY))
    assert record["problem"]["reproduction_steps_mentioned"]
    assert record["problem"]["code_example_found"]
    assert record["problem"]["expected_behavior_mentioned"]
    assert not record["problem"]["actual_behavior_mentioned"]
    assert record["scores"]["reproducibility"] == 25
    upstream.raw["body"] = AXIOS.replace("### To Reproduce", "### Other")
    comparison = json.loads(run("analyze", KEY))
    assert comparison["scores"]["reproducibility"] == 10
    assert {k: v for k, v in record["scores"].items() if k != "reproducibility"} == {
        k: v for k, v in comparison["scores"].items() if k != "reproducibility"
    }
    assert record["availability"] == comparison["availability"] == "no conflict found"
    assert record["rules"] == comparison["rules"]


def test_many_malformed_html_openers_do_not_hide_a_later_heading():
    body = "<code " * 10000 + "\n### To Reproduce\n1. Open the page."
    assert problem_signals(body, set()).reproduction_steps_mentioned
