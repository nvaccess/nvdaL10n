# A part of NonVisual Desktop Access (NVDA)
# Copyright (C) 2026 NV Access Limited
# This file may be used under the terms of the GNU General Public License, version 2 or later, as modified by the NVDA license.
# For full terms and any additional permissions, see the NVDA license file: https://github.com/nvaccess/nvda/blob/master/copying.txt

import unittest
from html.parser import HTMLParser

import markdown

from keyCommandsDoc import KeyCommandsPreprocessor


def generateKeyCommands(lines: list[str]) -> str:
	preprocessor = KeyCommandsPreprocessor(None)
	return "\n".join(preprocessor.run(lines))


class _LinkCollector(HTMLParser):
	"""Collect (href, title, text) for every <a> in the parsed document."""

	def __init__(self):
		super().__init__()
		self.links: list[tuple[str | None, str | None, str]] = []
		self._current: tuple[str | None, str | None] | None = None
		self._text: list[str] = []

	def handle_starttag(self, tag, attrs):
		if tag == "a":
			attributes = dict(attrs)
			self._current = (attributes.get("href"), attributes.get("title"))
			self._text = []

	def handle_data(self, data):
		if self._current is not None:
			self._text.append(data)

	def handle_endtag(self, tag):
		if tag == "a" and self._current is not None:
			href, title = self._current
			self.links.append((href, title, "".join(self._text)))
			self._current = None


def parsedLinks(markdownText: str) -> list[tuple[str | None, str | None, str]]:
	html = markdown.markdown(markdownText, extensions=["extra"])
	collector = _LinkCollector()
	collector.feed(html)
	return collector.links


def document(includedLines: list[str]) -> list[str]:
	return [
		"# User Guide",
		"<!-- KC:title: Key Commands -->",
		"## Remote Access {#RemoteAccess}",
		"<!-- KC:beginInclude -->",
		*includedLines,
		"<!-- KC:endInclude -->",
		"### Secure Mode {#SecureMode}",
		"Secure mode text.",
	]


class TestOmittedHeadingLinks(unittest.TestCase):
	def testLinkToOmittedHeadingPointsAtUserGuide(self):
		result = generateKeyCommands(
			document(["| Connect | Unavailable in [secure mode](#SecureMode). |"])
		)
		self.assertEqual(
			[("userGuide.html#SecureMode", None, "secure mode")],
			parsedLinks(result),
		)

	def testLinkToIncludedHeadingStaysLocal(self):
		result = generateKeyCommands(document(["See [remote access](#RemoteAccess)."]))
		self.assertEqual(
			[("#RemoteAccess", None, "remote access")],
			parsedLinks(result),
		)

	def testUnknownFragmentIsLeftAlone(self):
		result = generateKeyCommands(document(["See [missing](#NoSuchHeading)."]))
		self.assertEqual(
			[("#NoSuchHeading", None, "missing")],
			parsedLinks(result),
		)

	def testLinkTitleIsKeptWhenRewriting(self):
		result = generateKeyCommands(
			document(['Unavailable in [secure mode](#SecureMode "Secure Mode").'])
		)
		self.assertEqual(
			[("userGuide.html#SecureMode", "Secure Mode", "secure mode")],
			parsedLinks(result),
		)

	def testLiteralExamplesAreNotRewritten(self):
		result = generateKeyCommands(
			document(
				[
					"Write `[secure mode](#SecureMode)` to link there.",
					"",
					"```markdown",
					"[secure mode](#SecureMode)",
					"```",
					"",
					"But [secure mode](#SecureMode) itself is a real link.",
				]
			)
		)
		# The literal examples survive as written...
		self.assertIn("`[secure mode](#SecureMode)`", result)
		self.assertIn("\n[secure mode](#SecureMode)\n", result)
		# ...and only the real link becomes an anchor, pointing at the guide.
		self.assertEqual(
			[("userGuide.html#SecureMode", None, "secure mode")],
			parsedLinks(result),
		)


if __name__ == "__main__":
	unittest.main()
