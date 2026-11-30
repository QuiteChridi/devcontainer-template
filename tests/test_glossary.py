"""GLOSSARY.md is a glossary and nothing else: each entry says what a term
is, in one or two sentences, with no code spans (paths, commands, keys).
Behaviour and decisions belong in docs/ and docs/adr/ (docs/agents/domain.md).
"""

import re
import unittest

from support import ROOT

ENTRY = re.compile(r"^\*\*(?P<term>[^*]+)\*\*:\n(?P<definition>(?:(?!_Avoid_:).+\n)+)", re.MULTILINE)
SENTENCE_END = re.compile(r"[.!?](?:\s|$)")


def entries():
    text = (ROOT / "GLOSSARY.md").read_text(encoding="utf-8")
    return [(m["term"], m["definition"].strip()) for m in ENTRY.finditer(text)]


class GlossaryTest(unittest.TestCase):

    def test_the_glossary_has_entries(self):
        # Guards the other tests against a format change that matches nothing.
        self.assertGreater(len(entries()), 5)

    def test_every_definition_is_one_or_two_sentences(self):
        long = [term for term, definition in entries() if len(SENTENCE_END.findall(definition)) > 2]
        self.assertEqual(long, [], "definitions longer than two sentences")

    def test_no_definition_holds_a_code_span(self):
        coded = [term for term, definition in entries() if "`" in definition]
        self.assertEqual(coded, [], "definitions with paths, commands or keys")


if __name__ == "__main__":
    unittest.main()
