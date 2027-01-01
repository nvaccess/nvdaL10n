# A part of NonVisual Desktop Access (NVDA)
# Copyright (C) 2010-2026 NV Access Limited, Mesar Hameed, Takuya Nishimoto
# This file may be used under the terms of the GNU General Public License, version 2 or later, as modified by the NVDA license.
# For full terms and any additional permissions, see the NVDA license file: https://github.com/nvaccess/nvda/blob/master/copying.txt

"""
Generates the Key Commands document from the User Guide.
Works as a Python Markdown Extension:
https://python-markdown.github.io/extensions/

Refer to user guide standards for more information on syntax rules:
https://github.com/nvaccess/nvda/blob/master/projectDocs/dev/documentation/userGuideStandards.md
"""

import re
from collections.abc import Iterator
from enum import Enum, IntEnum, StrEnum, auto
from html.parser import HTMLParser

from markdown import Extension, Markdown
from markdown.preprocessors import Preprocessor

LINE_END = "\r\n"


class Section(IntEnum):
	"""Sections must be nested in this order."""

	HEADER = auto()
	BODY = auto()


class Command(StrEnum):
	TITLE = "title"
	BEGIN_INCLUDE = "beginInclude"
	END_INCLUDE = "endInclude"
	SETTING = "setting"
	SETTINGS_SECTION = "settingsSection"


class Regex(Enum):
	COMMAND = re.compile(r"^<!-- KC:(?P<cmd>[^:\s]+)(?:: (?P<arg>.*))? -->$")
	HEADING = re.compile(r"^(?P<id>#+)(?P<txt>.*)$")
	HEADING_ID = re.compile(r"\{#([A-Za-z0-9_-]+)\}")
	# A fragment link, keeping any title: [text](#Heading "Title")
	FRAGMENT_LINK = re.compile(
		r"\]\(#(?P<id>[A-Za-z0-9_-]+)(?P<title>\s+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?\)"
	)
	CODE_FENCE = re.compile(r"^\s*(?P<fence>`{3,}|~{3,})")
	CODE_SPAN = re.compile(r"(?P<ticks>`+)(?:(?!(?P=ticks)).)*?(?P=ticks)")
	SETTING_SINGLE_KEY = re.compile(r"^[^|]+?[:：]\s*(.+?)\s*$")
	TABLE_ROW = re.compile(r"^(\|.*\|)$")


class KeyCommandsError(Exception):
	"""Raised due to an error encountered in the User Guide related to generation of the Key Commands document."""


class KeyCommandsExtension(Extension):
	# Magic number, priorities are not well documented.
	# It's unclear what the range of priorities are to compare to, but 25 seems to work, 1 doesn't.
	# See https://python-markdown.github.io/extensions/api/#registries
	PRIORITY = 25

	def extendMarkdown(self, md: Markdown):
		md.preprocessors.register(KeyCommandsPreprocessor(md), "key_commands", self.PRIORITY)


class _HeadingIdCollector(HTMLParser):
	"""Collect the C{id} of every heading in rendered HTML, in order."""

	def __init__(self):
		super().__init__()
		self.ids: list[str | None] = []

	def handle_starttag(self, tag, attrs):
		if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
			self.ids.append(dict(attrs).get("id"))


class KeyCommandsPreprocessor(Preprocessor):
	def __init__(self, md: Markdown | None):
		super().__init__(md)
		self.initialize()

	def initialize(self):
		self._ugLines: Iterator[str] = iter(())
		self._kcLines: list[str] = []
		#: The current section of the key commands file.
		self._kcSect: Section = Section.HEADER
		#: The current stack of headings, each with the index of that
		#: heading occurrence in the full user guide (None when the line
		#: was not collected as a heading occurrence, for example a
		#: literal heading inside a fenced block).
		self._headings: list[tuple[re.Match, int | None]] = []
		#: The 0 based level of the last heading in L{_headings} written to the key commands file.
		self._kcLastHeadingLevel: int = -1
		#: Whether lines which aren't commands should be written to the key commands file as is.
		self._kcInclude: bool = False
		#: The header row for settings sections.
		self._settingsHeaderRow: str | None = None
		#: The number of layouts for settings in a settings section.
		self._settingsNumLayouts: int = 0
		#: The current line number being processed, used to present location of syntax errors
		self._lineNum: int = 0
		# We want to skip the title line to replace it with the KC:TITLE command argument.
		self._skippedTitle = False
		#: Every heading line in the full user guide, in document order.
		#: A heading is identified by its index in this list, never by
		#: its ID alone: extraction can renumber auto-generated IDs, so
		#: the same ID string can belong to a different heading in the
		#: key commands document than in the full guide.
		self._ugHeadings: list[str] = []
		#: Index into L{_ugHeadings} for each heading line, by its
		#: 0 based line number in the full user guide.
		self._ugHeadingByLine: dict[int, int] = {}
		#: Headings written to the key commands document, in the order
		#: written, as (index into L{_ugHeadings} or None, heading
		#: line). The key commands title has no user guide occurrence.
		self._kcHeadings: list[tuple[int | None, str]] = []

	@staticmethod
	def _isFenceClose(line: str, fenceMatch: re.Match | None, fence: str) -> bool:
		"""Whether C{line} closes a fenced code block opened by C{fence}.

		A closing fence uses the same character, is at least as long as
		the opening fence, and carries no info string, so a shorter
		fence line inside a longer block stays literal.
		"""
		return bool(
			fenceMatch
			and fenceMatch.group("fence")[0] == fence[0]
			and len(fenceMatch.group("fence")) >= len(fence)
			and not line[fenceMatch.end() :].strip()
		)

	@classmethod
	def _collectHeadings(cls, lines: list[str]) -> tuple[list[str], dict[int, int]]:
		"""Heading lines in C{lines}, in document order, with line numbers.

		Returns the heading lines and a mapping from 0 based line
		number to index in that list. Headings inside fenced code
		blocks are literal examples, not heading targets, and are
		ignored.
		"""
		headings: list[str] = []
		byLine: dict[int, int] = {}
		fence: str | None = None
		for lineNum, rawLine in enumerate(lines):
			line = rawLine.strip()
			fenceMatch = Regex.CODE_FENCE.value.match(line)
			if fence is not None:
				if cls._isFenceClose(line, fenceMatch, fence):
					fence = None
				continue
			if fenceMatch:
				fence = fenceMatch.group("fence")
				continue
			if Regex.HEADING.value.match(line):
				byLine[lineNum] = len(headings)
				headings.append(line)
		return headings, byLine

	@staticmethod
	def _renderedHeadingIds(headingLines: list[str]) -> list[str] | None:
		"""IDs the renderer gives C{headingLines}, in the same order.

		The heading lines are rendered on their own with the same
		extensions that assign heading IDs in the generated documents:
		C{extra} (its C{attr_list} part applies explicit C{{#id}}
		attributes) and C{toc} (which generates an ID from the heading
		text for every heading without one, reserving every explicit
		ID in the document before generating any). Asking the renderer
		keeps this in step with the IDs in the HTML output instead of
		reimplementing its slug and uniqueness rules here.

		Returns None when the renderer does not produce exactly one
		heading with an ID per input line, for example a line such as
		C{####### Too deep} that extraction treats as a heading but
		the renderer treats as a paragraph. Callers then fall back to
		explicit IDs only rather than guess which heading is which.
		"""
		if not headingLines:
			return []
		html = Markdown(extensions=["markdown.extensions.extra", "markdown.extensions.toc"]).convert(
			"\n\n".join(line.strip() for line in headingLines)
		)
		collector = _HeadingIdCollector()
		collector.feed(html)
		if len(collector.ids) != len(headingLines) or not all(collector.ids):
			return None
		return collector.ids

	@classmethod
	def _headingIds(cls, headingLines: list[str]) -> list[str | None]:
		"""ID of each heading in C{headingLines}, in the same order.

		An entry is None when the heading's ID cannot be established:
		it has no explicit C{{#id}} and the renderer did not confirm
		the heading list (see L{_renderedHeadingIds}).
		"""
		rendered = cls._renderedHeadingIds(headingLines)
		if rendered is not None:
			return list(rendered)
		ids: list[str | None] = []
		for line in headingLines:
			explicit = Regex.HEADING_ID.value.search(line)
			ids.append(explicit.group(1) if explicit else None)
		return ids

	def run(self, lines: list[str]) -> list[str]:
		# Collect every heading in the full user guide before
		# extraction, so each heading keeps its identity whether or
		# not it is included below. Fragment links in the guide use
		# the full guide's IDs, which extraction can renumber.
		self._ugHeadings, self._ugHeadingByLine = self._collectHeadings(lines)
		self._kcHeadings = []
		# Turn this into an iterator so we can use next() to seek through lines.
		self._ugLines = iter(lines)
		for line in self._ugLines:
			line = line.strip()
			self._lineNum += 1

			# We want to skip the title line to replace it with the KC:TITLE command argument.
			if line.startswith("# ") and not self._skippedTitle:
				self._skippedTitle = True
				continue

			m = Regex.COMMAND.value.match(line)
			if m:
				self._command(**m.groupdict())
				continue

			m = Regex.HEADING.value.match(line)
			if m:
				# Every consumed line increments _lineNum exactly
				# once, so _lineNum - 1 is this line's index in the
				# full user guide.
				self._heading(m, occurrence=self._ugHeadingByLine.get(self._lineNum - 1))
				continue

			if self._kcInclude:
				self._kcLines.append(line)

		return self._rewriteHeadingLinks(self._kcLines)

	def _headingLinkTargets(self) -> dict[str, str]:
		"""Where a fragment link to each user guide heading should point.

		Maps a heading's ID in the full user guide to the link target
		for it in the key commands document: the heading's own ID
		there when that heading was included (extraction can renumber
		auto-generated IDs, for example the second of two "Notes"
		headings becomes C{notes} once the first is omitted), or the
		sibling user guide document when it was omitted. Headings
		whose ID cannot be established, and unknown fragments, are
		left unchanged by the caller.
		"""
		ugIds = self._headingIds(self._ugHeadings)
		kcIds = self._headingIds([line for _occurrence, line in self._kcHeadings])
		kcIdByOccurrence: dict[int, str | None] = {}
		for (occurrence, _line), kcId in zip(self._kcHeadings, kcIds, strict=True):
			if occurrence is not None:
				kcIdByOccurrence.setdefault(occurrence, kcId)
		targets: dict[str, str] = {}
		for occurrence, ugId in enumerate(ugIds):
			if ugId is None:
				continue
			if occurrence in kcIdByOccurrence:
				kcId = kcIdByOccurrence[occurrence]
				if kcId is None:
					continue
				target = f"#{kcId}"
			else:
				target = f"userGuide.html#{ugId}"
			# Duplicate explicit IDs are invalid in the guide and make
			# a fragment ambiguous there too. Prefer a target inside
			# this document over sending the reader to the guide.
			if ugId not in targets or targets[ugId].startswith("userGuide.html#"):
				targets[ugId] = target
		return targets

	def _rewriteHeadingLinks(self, kcLines: list[str]) -> list[str]:
		"""Repair fragment links whose heading identity changed or vanished.

		Included blocks can link to a heading that only exists in the
		full user guide (for example "Secure Mode"). In the key
		commands document such a fragment has no target, so link to
		the sibling user guide document instead. A link to an included
		heading whose auto-generated ID was renumbered by extraction
		is pointed at that heading's ID in this document. Links that
		already point at the right heading, and unknown fragments,
		are left unchanged.
		"""
		targets = self._headingLinkTargets()
		if not targets:
			return kcLines.copy()

		def replace(match: re.Match) -> str:
			target = targets.get(match.group("id"))
			if target is None or target == f"#{match.group('id')}":
				return match.group(0)
			return f"]({target}{match.group('title') or ''})"

		def rewriteLine(line: str) -> str:
			# Leave literal examples alone: only rewrite outside code spans.
			parts: list[str] = []
			pos = 0
			for span in Regex.CODE_SPAN.value.finditer(line):
				parts.append(Regex.FRAGMENT_LINK.value.sub(replace, line[pos : span.start()]))
				parts.append(span.group(0))
				pos = span.end()
			parts.append(Regex.FRAGMENT_LINK.value.sub(replace, line[pos:]))
			return "".join(parts)

		rewritten: list[str] = []
		fence: str | None = None
		for line in kcLines:
			fenceMatch = Regex.CODE_FENCE.value.match(line)
			if fence is not None:
				rewritten.append(line)
				if self._isFenceClose(line, fenceMatch, fence):
					fence = None
				continue
			if fenceMatch:
				fence = fenceMatch.group("fence")
				rewritten.append(line)
				continue
			rewritten.append(rewriteLine(line))
		return rewritten

	def _command(self, cmd: Command | None = None, arg: str | None = None):
		# Handle header commands.
		if cmd == Command.TITLE.value:
			if self._kcSect > Section.HEADER:
				raise KeyCommandsError(f"{self._lineNum}, title command is not valid here")
			# Write the title and two blank lines to complete the header section.
			self._kcLines.append("# " + arg + LINE_END * 2)
			# The title is a heading in this document, so it takes
			# part in auto-generated ID numbering here.
			self._kcHeadings.append((None, "# " + arg))
			# Add table of contents marker
			self._kcLines.append("[TOC]" + LINE_END * 2)
			self._kcSect = Section.BODY
			return

		elif self._kcSect == Section.HEADER:
			raise KeyCommandsError(f"{self._lineNum}, title must be the first command")

		if cmd == Command.BEGIN_INCLUDE.value:
			self._writeHeadings()
			self._kcInclude = True
		elif cmd == Command.END_INCLUDE.value:
			self._kcInclude = False
			self._kcLines.append("")

		elif cmd == Command.SETTINGS_SECTION.value:
			# The argument is the table header row for the settings section.
			# Replace legacy t2t header syntax with markdown syntax.
			# TODO: when migrating all userGuide translations to po files,
			# update the base userGuide to replace the legacy syntax with markdown syntax
			# and remove this.
			self._settingsHeaderRow = arg.replace("||", "|")
			# There are name and description columns.
			# Each of the remaining columns provides keystrokes for one layout.
			# There's one less delimiter than there are columns, hence subtracting 1 instead of 2.
			self._settingsNumLayouts = arg.strip("|").count("|") - 1
			if self._settingsNumLayouts < 1:
				raise KeyCommandsError(
					f"{self._lineNum}, settingsSection command must specify the header row for a table"
					" summarising the settings",
				)

		elif cmd == Command.SETTING.value:
			self._handleSetting()

		else:
			raise KeyCommandsError(f"{self._lineNum}, Invalid command {cmd}")

	def _seekNonEmptyLine(self) -> str:
		"""Seeks to the next non-empty line in the user guide."""
		line = next(self._ugLines).strip()
		self._lineNum += 1
		while not line:
			try:
				line = next(self._ugLines).strip()
			except StopIteration:
				return line
			self._lineNum += 1
		return line

	def _areHeadingsPending(self) -> bool:
		return self._kcLastHeadingLevel < len(self._headings) - 1

	def _writeHeadings(self):
		level = self._kcLastHeadingLevel + 1
		# Only write headings we haven't yet written.
		for level, (heading, occurrence) in enumerate(self._headings[level:], level):  # noqa: B020
			self._kcLines.append(heading.group(0))
			self._kcHeadings.append((occurrence, heading.group(0)))
		self._kcLastHeadingLevel = level

	def _heading(self, m: re.Match, appendHeading: bool = True, occurrence: int | None = None):
		# We work with 0 based heading levels.
		# Ignoring the title, the highest heading in a markdown document is 2 (##).
		# Thus why we must subtract 2 here.
		level = len(m.group("id")) - 2
		try:
			del self._headings[level:]
		except IndexError:
			pass
		if appendHeading:
			self._headings.append((m, occurrence))
		self._kcLastHeadingLevel = min(self._kcLastHeadingLevel, level - 1)

	def _handleSetting(self):
		if not self._settingsHeaderRow:
			raise KeyCommandsError(
				"%d, setting command cannot be used before settingsSection command" % self._lineNum,  # noqa: UP031
			)

		tableHeadersRequired = False
		if not self._kcLines[-2].startswith("|"):
			# We are currently not in a table so a header row needs to be written.
			tableHeadersRequired = True

		# The next line should be a heading which is the name of the setting.
		line = self._seekNonEmptyLine()
		m = Regex.HEADING.value.match(line)
		if not m:
			raise KeyCommandsError(f"{self._lineNum}, setting command must be followed by heading")
		name = m.group("txt")
		# Although we will present the heading text as a table row rather than a heading,
		# we still must track the heading in order to:
		# Forget any previous headings deeper than this one, and
		# to keep the current heading level up to date.
		self._heading(m, appendHeading=False)

		# The next few lines should be table rows for each layout.
		# Alternatively, if the key is common to all layouts,
		# there will be a single line of text specifying the key after a colon.
		keys: list[str] = []
		line = self._seekNonEmptyLine()
		m = Regex.SETTING_SINGLE_KEY.value.match(line)
		if m:
			keys.append(m.group(1))
		else:
			firstLoop = True
			for _layout in range(self._settingsNumLayouts):
				if firstLoop:
					firstLoop = False
				else:
					line = self._seekNonEmptyLine()

				if not Regex.TABLE_ROW.value.match(line):
					raise KeyCommandsError(
						f"{self._lineNum}, setting command: "
						"There must be one table row for each keyboard layout",
					)

				# This is a table row.
				# The key will be the second column.
				try:
					key = line.strip("|").split("|")[1].strip()
				except IndexError:
					raise KeyCommandsError(
						f"{self._lineNum}, setting command: Key entry not found in table row.",
					)
				else:
					keys.append(key)

		if 1 == len(keys) < self._settingsNumLayouts:
			# The key has only been specified once, so it is the same in all layouts.
			key = keys[0]
			keys[1:] = (key for _layout in range(self._settingsNumLayouts - 1))

		# There should now be a blank line.
		line = next(self._ugLines).strip()
		self._lineNum += 1
		if line:
			raise KeyCommandsError(
				f"{self._lineNum}, setting command: The keyboard shortcuts must be followed by a blank line. "
				"Multiple keys must be included in a table. "
				f"Erroneous key: {key}",
			)

		# Finally, the next line should be the description.
		desc = self._seekNonEmptyLine()

		if self._areHeadingsPending():
			# There are new headings to write.
			# If there was a previous settings table, it ends here, so write a blank line.
			self._kcLines.append("")
			self._writeHeadings()
			# New headings were written, so we need to output the header row.
			tableHeadersRequired = True

		if tableHeadersRequired:
			self._kcLines.append(self._settingsHeaderRow)
			numCols = self._settingsNumLayouts + 2  # name + description + layouts
			self._kcLines.append("|" + "---|" * numCols)
		else:
			# this is a continuation of a table.
			# Therefore, remove the blank line previously added to end the table.
			del self._kcLines[-1]

		self._kcLines.append(f"| {name} | {' | '.join(keys)} | {desc} |")
		# Indicate the end of the table with a blank line.
		# Note that this may end up getting removed on the next call
		# if another setting continues this table.
		self._kcLines.append("")
