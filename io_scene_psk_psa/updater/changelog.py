"""Parse CHANGELOG.md into per-version patch notes for the updater.

Pure Python (no bpy) so it can be tested outside Blender. Expected format:

    ## 9.5.0 - 2026-12-23
    - A user-facing note
    - Another note

Headings that are not versions (e.g. `## Unreleased`) and text before the first version are ignored.
"""
import re
from dataclasses import dataclass, field

_HEADING_RE = re.compile(r'^##\s+\[?v?(\d+(?:\.\d+){1,2})\]?\s*(?:[-–—]\s*(.*?))?\s*$')
_VERSION_RE = re.compile(r'^\s*v?(\d+(?:\.\d+){0,2})\s*$')
_BULLET_RE = re.compile(r'^\s*[-*•]\s+')


@dataclass
class ChangelogSection:
    version: tuple
    date: str = ''
    notes: list = field(default_factory=list)

    @property
    def heading(self):
        return f'v{format_version(self.version)}' + (f'  ({self.date})' if self.date else '')


def parse_version(text):
    """'9.4.1' / 'v9.5' -> (9, 4, 1) / (9, 5, 0); None when it is not a plain version."""
    match = _VERSION_RE.match(text) if isinstance(text, str) else None
    if not match:
        return None
    parts = [int(part) for part in match.group(1).split('.')]
    return tuple(parts + [0] * (3 - len(parts)))


def format_version(version):
    return '.'.join(str(part) for part in version) if version else '?'


def parse_changelog(text):
    """The version sections, newest first."""
    sections = []
    current = None
    for raw_line in (text or '').splitlines():
        heading = _HEADING_RE.match(raw_line.rstrip())
        if heading:
            current = ChangelogSection(parse_version(heading.group(1)), (heading.group(2) or '').strip())
            sections.append(current)
        elif raw_line.startswith('#'):
            current = None  # Any other heading ends the section.
        elif current is not None and raw_line.strip():
            if _BULLET_RE.match(raw_line):
                current.notes.append(_BULLET_RE.sub('', raw_line).strip())
            elif current.notes and raw_line[:1].isspace():
                current.notes[-1] += ' ' + raw_line.strip()
            else:
                current.notes.append(raw_line.strip())
    sections.sort(key=lambda section: section.version, reverse=True)
    return sections


def sections_between(sections, installed, latest):
    """The sections newer than `installed`, up to and including `latest`."""
    return [section for section in sections if installed < section.version <= latest]
