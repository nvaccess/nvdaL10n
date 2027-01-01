# A part of NonVisual Desktop Access (NVDA)
# Copyright (C) 2026 NV Access Limited
# This file may be used under the terms of the GNU General Public License, version 2 or later, as modified by the NVDA license.
# For full terms and any additional permissions, see the NVDA license file: https://github.com/nvaccess/nvda/blob/master/copying.txt

import unittest

from keyCommandsDoc import KeyCommandsPreprocessor


def generateKeyCommands(lines: list[str]) -> str:
	preprocessor = KeyCommandsPreprocessor(None)
	return "\n".join(preprocessor.run(lines))


class TestOmittedHeadingLinks(unittest.TestCase):
	def testLinkToOmittedHeadingPointsAtUserGuide(self):
		result = generateKeyCommands(
			[
				"# User Guide",
				"<!-- KC:title: Key Commands -->",
				"## Remote Access {#RemoteAccess}",
				"<!-- KC:beginInclude -->",
				"| Connect | Unavailable in [secure mode](#SecureMode). |",
				"<!-- KC:endInclude -->",
				"### Secure Mode {#SecureMode}",
				"Secure mode text.",
			]
		)
		self.assertIn("[secure mode](userGuide.html#SecureMode)", result)

	def testLinkToIncludedHeadingStaysLocal(self):
		result = generateKeyCommands(
			[
				"# User Guide",
				"<!-- KC:title: Key Commands -->",
				"## Remote Access {#RemoteAccess}",
				"<!-- KC:beginInclude -->",
				"See [remote access](#RemoteAccess).",
				"<!-- KC:endInclude -->",
			]
		)
		self.assertIn("[remote access](#RemoteAccess)", result)

	def testUnknownFragmentIsLeftAlone(self):
		result = generateKeyCommands(
			[
				"# User Guide",
				"<!-- KC:title: Key Commands -->",
				"## Remote Access {#RemoteAccess}",
				"<!-- KC:beginInclude -->",
				"See [missing](#NoSuchHeading).",
				"<!-- KC:endInclude -->",
			]
		)
		self.assertIn("[missing](#NoSuchHeading)", result)


if __name__ == "__main__":
	unittest.main()
