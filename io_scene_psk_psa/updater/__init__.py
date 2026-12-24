"""Updates this fork of the add-on from its GitHub repository.

A version is published by raising `version` in blender_manifest.toml, with its notes at the top of CHANGELOG.md, and
pushing that to the repository's `master` branch. Pushes that keep the version are not offered to anyone.
"""
import bpy

from . import changelog, check, install, operators, prompt, ui, user_state

_classes = (ui.PSX_AP_preferences, *operators.CLASSES, ui.PSK_PT_update)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)
    if not check.is_development_copy():
        install.remove_leftovers(check.ADDON_DIR)
    prompt.register()


def unregister():
    prompt.unregister()
    check.cancel()
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
