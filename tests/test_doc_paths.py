"""Every repo path the docs name exists, so a move or a removal can't leave
docs pointing at nothing: relative Markdown links, and code spans that start
with a top-level entry of the repo (`template/...`, `docs/...`, `bin/...`).

`.devcontainer/` stands for any repo's installed config, which is a copy of
the template config plus the marker `sandbox update` writes, so those paths
are checked against `template/`. This repo's own installed copy is skipped:
it is regenerated from `template/`.
"""

import os
import re
import subprocess
import unittest

from support import ROOT

CODE_SPAN = re.compile(r"`([^`\s]+)`")
LINK = re.compile(r"\]\(([^)\s]+)\)")
INSTALLED = ".devcontainer"
MARKER = re.search(r'^MARKER_NAME = "([^"]+)"', (ROOT / "bin" / "sandbox").read_text(), re.MULTILINE)[1]


def tracked():
    return subprocess.run(["git", "ls-files"], cwd=str(ROOT), capture_output=True, text=True,
                          check=True).stdout.splitlines()


def resolve(path):
    """<path> from the repo root, an installed config's path taken from template/."""
    first, _, rest = path.partition("/")
    if first == INSTALLED:
        return None if rest.rstrip("/") == MARKER else ROOT / "template" / rest
    return ROOT / path


def references(doc, top):
    text = (ROOT / doc).read_text(encoding="utf-8")
    for span in CODE_SPAN.findall(text):
        # Patterns such as features/<name>/ name no single file.
        if "/" in span and span.split("/")[0] in top and not re.search(r"[<>*{}]", span):
            yield span, resolve(span)
    for link in LINK.findall(text):
        if re.match(r"[a-z]+:|#", link):
            continue
        yield link, ROOT / os.path.dirname(doc) / link.split("#")[0]


class DocPathsTest(unittest.TestCase):

    def setUp(self):
        files = tracked()
        top = {f.split("/")[0] for f in files}
        docs = [f for f in files if f.endswith(".md") and not f.startswith(INSTALLED + "/")]
        self.refs = [(doc, ref, path) for doc in docs for ref, path in references(doc, top)]

    def test_the_docs_name_paths(self):
        # Guards the test below against a pattern that matches nothing.
        self.assertGreater(len(self.refs), 20)

    def test_every_path_the_docs_name_exists(self):
        missing = ["{}: {}".format(doc, ref) for doc, ref, path in self.refs
                   if path is not None and not path.exists()]
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
