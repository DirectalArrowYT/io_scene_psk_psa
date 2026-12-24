import textwrap

import bpy
from bpy.props import BoolProperty
from bpy.types import AddonPreferences, Panel

from . import check, user_state
from .changelog import format_version

NOTE_WRAP_WIDTH = 76


def get_preferences():
    addon = bpy.context.preferences.addons.get(user_state.PACKAGE)
    return addon.preferences if addon is not None else None


def draw_text(layout, text, wrap_width=NOTE_WRAP_WIDTH, icon='NONE'):
    """Blender's labels don't wrap on their own."""
    column = layout.column(align=True)
    for index, line in enumerate(textwrap.wrap(text, wrap_width) or ['']):
        column.label(text=line, icon=icon if index == 0 else ('BLANK1' if icon != 'NONE' else 'NONE'))


def draw_notes(layout, sections, max_lines, wrap_width=NOTE_WRAP_WIDTH):
    """Draw the patch notes as bulleted, wrapped labels, up to about `max_lines` lines."""
    column = layout.box().column(align=True)
    if not any(section.notes for section in sections):
        column.label(text='No patch notes for this version')
        return
    used = hidden = 0
    for section in sections:
        if used >= max_lines:
            hidden += len(section.notes)
            continue
        column.label(text=section.heading, icon='DOT')
        used += 1
        for note in section.notes:
            lines = textwrap.wrap(note.replace('**', ''), wrap_width - 4) or ['']
            if used + len(lines) > max_lines:
                hidden += 1
                continue
            for index, line in enumerate(lines):
                column.label(text=('  • ' if index == 0 else '     ') + line)
            used += len(lines)
    if hidden:
        column.label(text=f'...and {hidden} more in the full changelog', icon='THREE_DOTS')


def draw_status(layout, wrap_width=NOTE_WRAP_WIDTH):
    """The install button, or what the updater is doing."""
    state = check.state
    update = state.update
    if state.status == 'CHECKING':
        layout.label(text='Checking for updates...', icon='SORTTIME')
    elif state.status == 'DOWNLOADING':
        layout.label(text=f'Downloading... {state.downloaded_bytes / 1e6:.1f} MB', icon='IMPORT')
    elif state.status == 'INSTALLING':
        layout.label(text='Installing...', icon='IMPORT')
    elif state.status == 'INSTALLED':
        layout.label(text='Restart Blender to finish the update', icon='CHECKMARK')
        layout.operator('psk.update_restart', icon='FILE_REFRESH')
    elif update is not None and check.is_development_copy():
        draw_text(layout, f'v{format_version(update.version)} is out. This is a development copy, so update it with git',
                  wrap_width, icon='INFO')
    elif update is not None and not update.is_compatible:
        draw_text(layout, f'v{format_version(update.version)} needs Blender {format_version(update.blender_min)} or newer',
                  wrap_width, icon='ERROR')
    elif update is not None:
        row = layout.row()
        row.scale_y = 1.3
        row.operator('psk.update_install', text=f'Update to v{format_version(update.version)}', icon='IMPORT')
    if state.error:
        draw_text(layout, state.error, wrap_width, icon='ERROR')


class PSX_AP_preferences(AddonPreferences):
    bl_idname = user_state.PACKAGE

    show_update_popup: BoolProperty(
        name='Check for Updates on Startup',
        description='When Blender starts, look for a newer version of this add-on on GitHub and show its patch notes. '
                    "Needs Blender's Allow Online Access setting. Nothing is installed until you choose to",
        default=True,
    )

    def draw(self, context):
        state = check.state
        box = self.layout.box()
        box.label(text=f'Add-on Updates (installed: v{format_version(check.installed_version())})')
        box.prop(self, 'show_update_popup')
        skipped = user_state.get_version('skipped_version')
        if skipped is not None:
            row = box.row()
            row.label(text=f'Skipped v{format_version(skipped)}', icon='CANCEL')
            row.operator('psk.update_clear_skipped', text='Clear', icon='X')
        draw_status(box)
        if state.checked and state.update is None and state.status == 'IDLE' and not state.error:
            box.label(text='Up to date', icon='CHECKMARK')
        row = box.row(align=True)
        row.operator('psk.update_check', icon='FILE_REFRESH')
        row.operator('psk.update_whats_new', icon='TEXT')


class PSK_PT_update(Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'PSK Rig'
    bl_label = 'Add-on Update Available'

    @classmethod
    def poll(cls, context):
        return check.state.update is not None

    def draw(self, context):
        layout = self.layout
        update = check.state.update
        layout.label(text=f'v{format_version(check.installed_version())} installed, '
                          f'v{format_version(update.version)} available')
        draw_notes(layout, update.notes, max_lines=8, wrap_width=40)
        draw_status(layout, wrap_width=40)
        layout.operator('wm.url_open', text='Full Changelog', icon='URL').url = check.changelog_url()
