"""Find sentences about AI-assisted contributions in a project's policy documents.

A ban is reported only for a sentence that refuses AI-made contributions without
a condition. Anything softer is quoted for the operator to read, not decided.
"""

import re

MAX_BAN_LENGTH = 400  # Longer sentences are quoted, not interpreted.

AI_NAME = (
    r"(?:generative |gen[- ]?)?(?:AIs?|LLMs?|(?:large )?languages? models?(?: \(LLMs?\))?|"
    r"copilot|chatgpt|artificial intelligence)"
)
AI = re.compile(
    rf"\b(?:{AI_NAME}|claude|codex|generative (?:models?|tools?)|"
    r"ии|нейросет\w*|искусственн\w* интеллект\w*)\b",
    re.I,
)
_WORK = (
    r"(?:code|contents?|contributions?|patch(?:es)?|pull[- ]requests?|PRs?|commits|submissions?)"
    r"\b(?![- ](?:comments?|messages?|descriptions?|titles?|reviews?))"
)
_MADE = r"(?:assisted|generated|written|authored|created|produced|made|derived?)"
# Work made with AI, in either word order, or the use of AI for that work.
_AI_WORK = (
    rf"(?:\b{AI_NAME}(?:[- ]{_MADE})?(?: (?:tools?|or|and|\w+ed))? {_WORK}"
    rf"|\b{_WORK}[^.]{{0,60}}\b{_MADE}\b[^.]{{0,60}}\b{AI_NAME}\b"
    rf"|\b(?:use|usage) of [^.]{{0,20}}\b{AI_NAME}\b[^.]{{0,60}} (?:for|in) [^.]{{0,20}}\b{_WORK})"
)
_REFUSED = (
    r"(?:not (?:be )?(?:accepted|allowed|permitted|welcome|merged|committed|submitted)|"
    r"(?:be )?(?:prohibited|forbidden|banned|rejected|declined|closed))"
)
_REFUSE = (
    r"(?:(?:reject|decline|refuse|forbid|prohibit|ban)s?|(?:prohibited|forbidden) to|"
    r"(?:(?:do|does|will|can|must|shall|may)(?: not|n['’]t)|cannot|won['’]t|never) "
    r"(?:accept|allow|permit|merge|use|submit|open|send|contribute|commit|include|contain))"
)
_NAMES = rf"{AI_NAME}(?: ?(?:/|,|and|or) ?(?:no )?{AI_NAME})*"
BAN = re.compile(
    rf"\b{_REFUSE}\b[^.]{{0,60}}{_AI_WORK}"
    rf"|{_AI_WORK}[^.]{{0,60}} (?:is|are|will|must|shall|can)(?: \w+ly)? {_REFUSED}\b"
    # "No LLM-generated content, whether code or prose", "No AI / no LLMs for patches".
    rf"|^no {_NAMES}(?:[- ]{_MADE} {_WORK}| (?:tools? )?for [^.]{{0,30}}\b{_WORK})"
    # Complete short statements and headings: "Strict No LLM / No AI policy".
    rf"|^(?:strict(?:ly)? )?no {_NAMES}(?: tools?| policy)?[.!]?$"
    rf"|^(?:(?:we )?do not use )?{_NAMES}(?: tools?| usage| use)?"
    rf"(?: (?:is|are)(?: \w+ly)? {_REFUSED})[.!]?$"
    rf"|^(?:we )?do not (?:use|accept) {_NAMES}(?: tools?)?[.!]?$",
    re.I,
)
# Words that do not limit a ban, removed before looking for conditions.
_NEUTRAL = re.compile(
    r"\beven (?:if|when)\b|\bincluding,? but not limited to\b"
    r"|\bwithout (?:any |further |prior )*(?:review|notice|warning|discussion|comment|explanation)\b"
    r"|^(?:please,? |you )+",
    re.I,
)
CONDITION = re.compile(
    r"\b(?:unless|without|except\w*|only|if|when|where|until|however|but|provided|as long as|"
    r"you|your|they|entirely|fully|purely|solely|wholly|primarily|mostly|largely|significant\w*|"
    r"substantial\w*|low[- ](?:quality|effort)|slop|spam|mass|raw|blind\w*|"
    r"(?:un|non-?)(?:reviewed|disclosed|verified|tested|checked|edited|attributed)|"
    r"should|might|would|some|certain|former\w*|previous\w*|used to|propos\w*|consider\w*|"
    r"(?:not|never|no longer|n['’]t) (?:\w+ )?(?:prohibit|forbid|ban|reject|declin|refus)\w*)\b|\?",
    re.I,
)
_RU_AI = re.compile(
    r"\b(?:ии|нейросет\w*|искусственн\w* интеллект\w*|языков\w* модел\w*|LLM|ChatGPT|Copilot)\b",
    re.I,
)
_RU_WORK = re.compile(
    r"\b(?:вклад\w*|код\w*|патч\w*|изменени\w*|PR|пулл?[- ]?реквест\w*|pull request\w*)\b", re.I
)
_RU_BAN = re.compile(r"\b(?:запрещ\w*|не (?:принима|допуска)\w*|отклоня\w*)\b", re.I)
_RU_CONDITION = re.compile(
    r"\b(?:если|без|кроме|только|пока|но|однако|раньше|не (?:запрещ|отклоня)\w*)\b|\?", re.I
)
# A sentence worth quoting also restricts something and concerns contributions.
RESTRICTION = re.compile(
    r"\b(?:no|not|never|cannot|must|shall|only|without|requir\w*|disclos\w*|transparen\w*|"
    r"responsib\w*|human|recommended|expected|themselves|yourself|understood|non-negotiable|"
    r"prohibit\w*|forbid\w*|bann?(?:ed|s)?|reject\w*|declin\w*|closed?|"
    r"запрещ\w*|не|только|обязан\w*|должн\w*|указ\w*)\b|n['’]t\b",
    re.I,
)
SUBJECT = re.compile(
    rf"\b(?:{_WORK}|contribut\w+|issues?|discussions?|submi\w+|changes)\b"
    rf"|{_RU_WORK.pattern}",
    re.I,
)
EXAMPLE = re.compile(
    r"\b(?:e\.g|examples?|tutorial|templates?|samples?|another (?:project|organi[sz]ation))\b", re.I
)
REVERSAL = re.compile(r"(?:however|but|except\w*|unless|that said|otherwise|exceptions?)\b", re.I)
_ALERT = re.compile(r"(?m)^ {0,3}> ?\[!\w+\][ \t]*\n((?: {0,3}>.*(?:\n|\Z))*)")
_SENTENCE_END = re.compile(r"(?<=[.!?])(?<!e\.g\.)(?<!i\.e\.)(?<!etc\.)[*_]*\s+")


def paragraphs(text):
    """Yield (sentences, under_ai_heading) for each visible paragraph and list item.

    Headings are included, since "No AI policy" can be one. Sentences are raw.
    Quotations, code, comments, HTML, tables and passages introduced as examples
    are left out. This is a line scan, not a Markdown parser: unclear structure
    is skipped, so it can hide a rule but not turn an example into one.
    """
    text = re.sub(r"<!--.*?(?:-->|\Z)", "", text.replace("\r\n", "\n"), flags=re.S)
    # GitHub alerts such as "> [!IMPORTANT]" are the project's own words.
    text = _ALERT.sub(lambda m: "\n" + re.sub(r"(?m)^ {0,3}> ?", "", m[1]) + "\n", text)
    blocks = []  # (kind or "#" marks of a heading, lines)
    fence = None
    open_block = False
    for line in text.split("\n"):
        mark = re.match(r" {0,3}(`{3,}|~{3,})", line)
        if fence:
            if mark and mark[1].startswith(fence) and not line.strip(" \t`~"):
                fence = None
            continue
        if mark:
            fence, open_block = mark[1], False
            continue
        if not line.strip():
            open_block = False
            continue
        if open_block and blocks[-1][0] == "quote":
            continue
        indented = re.match(r" {4}| {0,3}\t", line)
        item = re.match(r"\s*(?:[-*+]|\d{1,3}[.)]) {1,4}(?=\S)(.*)", line)
        heading = re.match(r" {0,3}(#{1,6})[ \t]+(.*)", line)
        if indented and not open_block:
            continue
        if heading:
            blocks.append((heading[1], [heading[2].strip(" \t#")]))
            open_block = False
        elif re.match(r" {0,3}>", line):
            blocks.append(("quote", []))
            open_block = True
        elif re.match(r"\s*(?:[<|]|[-*+](?:\s{5}|\t))", line):
            open_block = False
        elif item:
            blocks.append(("item", [item[1]]))
            open_block = True
        elif open_block:
            blocks[-1][1].append(line.strip())
        else:
            blocks.append(("paragraph", [line.strip()]))
            open_block = True

    example_section = example_lead = False
    ai_level = 0  # Level of the heading that opened the current AI section.
    for kind, lines in blocks:
        content = " ".join(lines)
        if kind.startswith("#"):
            example_section, example_lead = bool(EXAMPLE.search(content)), False
            if AI.search(content):
                ai_level = ai_level or len(kind)
            elif len(kind) <= ai_level:
                ai_level = 0
        if not content or example_section or example_lead:
            if kind == "paragraph":
                example_lead = False
            continue
        example_lead = content.endswith(":") and bool(EXAMPLE.search(content))
        yield _SENTENCE_END.split(content), ai_level > 0


def plain(sentence):
    """Printable text without link targets and emphasis."""
    sentence = re.sub(r"\[([^\[\]\n]*)\]\([^()\n]*\)", r"\1", sentence)
    sentence = re.sub(r"\*+|(?<!\w)_+|_+(?!\w)", "", sentence)
    return " ".join("".join(c if c.isprintable() else " " for c in sentence).split())


def is_ban(sentence):
    """Whether a plain sentence refuses AI-made contributions unconditionally."""
    if len(sentence) > MAX_BAN_LENGTH or EXAMPLE.search(sentence):
        return False
    if _RU_AI.search(sentence) and _RU_WORK.search(sentence) and _RU_BAN.search(sentence):
        return not _RU_CONDITION.search(sentence)
    sentence = _NEUTRAL.sub("", sentence)
    return bool(BAN.search(sentence)) and not CONDITION.search(sentence)


def restrictions(text, *, rules_document=False, ai_document=False):
    """Return (sentence, is_ban) for every visible sentence that restricts AI use.

    In an AI policy, or under an AI heading in contribution rules, a sentence need
    not name AI again. Outside contribution rules, such as in the README of an AI
    library, it must also concern contributions.
    """
    found = []
    for raw, ai_section in paragraphs(text):
        about_ai = ai_document or (ai_section and rules_document)
        sentences = [plain(sentence) for sentence in raw]
        for sentence, following in zip(sentences, [*sentences[1:], ""], strict=True):
            if is_ban(sentence):
                found.append((sentence, not REVERSAL.match(following)))
            elif (
                sentence.count(" ") > 2  # Not a bare heading such as "Disclosure".
                and (about_ai or AI.search(sentence))
                and RESTRICTION.search(sentence)
                and (rules_document or SUBJECT.search(sentence))
            ):
                found.append((sentence, False))
    return found
