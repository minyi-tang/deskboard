import importlib.util
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "..", ".github", "scripts", "check_pr_description.py")
spec = importlib.util.spec_from_file_location("check_pr_description", PATH)
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)

TEMPLATE = os.path.join(HERE, "..", ".github", "pull_request_template.md")


def test_titles_need_a_known_tag_in_brackets():
    assert check.title_problems("[Sources] Collect Copilot sessions") == []
    assert check.title_problems("[Fix][Board] Count drafts once") == []
    assert check.title_problems("Collect Copilot sessions") != []
    assert check.title_problems("[Sources]Collect") != []
    assert check.title_problems("[Misc] Tidy up") != []
    assert check.title_problems(None) != []


def test_the_untouched_template_fails():
    with open(TEMPLATE) as f:
        problems = check.body_problems(f.read())
    assert problems == [
        "`## Motivation` is empty. Say it in a sentence or two.",
        "`## Modifications` is empty. Say it in a sentence or two.",
    ]


def test_a_filled_template_passes():
    with open(TEMPLATE) as f:
        body = f.read()
    body = body.replace("## Motivation\n", "## Motivation\n\nThe board missed Copilot sessions.\n")
    body = body.replace("## Modifications\n", "## Modifications\n\nAdds a source for them.\n")
    assert check.body_problems(body) == []


def test_a_description_without_the_headings_fails():
    assert len(check.body_problems("fixed stuff")) == 2
    assert len(check.body_problems(None)) == 2
