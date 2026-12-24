"""Small answers that must outlive updates: the skipped version and the last version that was run.

Add-on preferences only persist when Blender's preferences are saved, so these are kept in a file instead.
"""
import json
from pathlib import Path

import bpy

from .changelog import format_version, parse_version

PACKAGE = __package__.rpartition('.')[0]


def _path():
    try:
        folder = bpy.utils.extension_path_user(PACKAGE, create=True)
    except ValueError:  # Installed as a legacy add-on.
        folder = bpy.utils.user_resource('CONFIG', path='io_scene_psk_psa', create=True)
    return Path(folder) / 'updater.json'


def _load():
    try:
        state = json.loads(_path().read_text(encoding='utf-8'))
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def get_version(key):
    return parse_version(_load().get(key))


def set_version(key, version):
    """Remember a version (None forgets it)."""
    state = _load()
    if version is None:
        state.pop(key, None)
    else:
        state[key] = format_version(version)
    try:
        _path().write_text(json.dumps(state, indent=2), encoding='utf-8')
    except OSError as error:
        print(f'PSK/PSA updater: could not save its settings: {error}')
