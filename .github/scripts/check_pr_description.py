#!/usr/bin/env python3
"""Check a pull request's title and description against CONTRIBUTING.md.

The title starts with an area tag in brackets, and the Motivation and
Modifications sections of the template hold real text. Reads the pull request
from the event file GitHub Actions provides (GITHUB_EVENT_PATH).
"""
import json
import os
import re
import sys

TAGS = [
    "Board",
    "Sources",
    "Agent",
    "Recall",
    "Shell",
    "Config",
    "Docs",
    "CI",
    "Test",
    "Fix",
    "Refactor",
]
REQUIRED = ["Motivation", "Modifications"]
TITLE = re.compile(r"^(\[[^\[\]]+\])+ \S")
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
HEADING = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)


def title_problems(title):
    if not TITLE.match(title or ""):
        return [
            "The title must start with a tag in brackets, for example `[Sources] Collect Copilot sessions`."
        ]
    tags = re.findall(r"\[([^\[\]]+)\]", title.split("] ")[0] + "]")
    if not any(tag in TAGS for tag in tags):
        return [
            "The title needs at least one of these tags: %s." % ", ".join("[%s]" % t for t in TAGS)
        ]
    return []


def sections(body):
    """Heading name to the text under it, with template comments removed."""
    body = COMMENT.sub("", body or "")
    found = {}
    marks = list(HEADING.finditer(body))
    for i, mark in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(body)
        found[mark.group(1)] = body[mark.end() : end].strip()
    return found


def body_problems(body):
    found = sections(body)
    problems = []
    for name in REQUIRED:
        if name not in found:
            problems.append(
                "The description has no `## %s` section. Keep the template's headings." % name
            )
        elif not found[name]:
            problems.append("`## %s` is empty. Say it in a sentence or two." % name)
    return problems


def main():
    with open(os.environ["GITHUB_EVENT_PATH"]) as f:
        pull = json.load(f)["pull_request"]
    problems = title_problems(pull.get("title")) + body_problems(pull.get("body"))
    for problem in problems:
        print("::error::" + problem)
    if problems:
        print("See CONTRIBUTING.md, 'Pull requests'.")
        return 1
    print("The title and description follow CONTRIBUTING.md.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
