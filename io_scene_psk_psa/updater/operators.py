import platform
import subprocess
import textwrap

import bpy
from bpy.types import Operator

from . import check, prompt, user_state
from .changelog import format_version
from .ui import draw_notes, draw_text, get_preferences


def _in_window(function):
    """Call `function` with a window in the context, as timers have none. False if there is no window yet."""
    window_manager = bpy.context.window_manager
    if window_manager is None or not window_manager.windows:
        return False
    window = window_manager.windows[0]
    with bpy.context.temp_override(window=window, screen=window.screen):
        function()
    return True


def _has_unsaved_work():
    return bpy.data.is_dirty or bpy.app.is_job_running('RENDER')


def _restart():
    command = [bpy.app.binary_path]
    if bpy.data.filepath:
        command.append(bpy.data.filepath)
    if platform.system() == 'Windows':
        subprocess.Popen(command, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    else:
        subprocess.Popen(command, start_new_session=True)
    bpy.ops.wm.quit_blender()


def _show_error():
    message = check.state.error

    def draw(self, context):
        for line in textwrap.wrap(message, 80):
            self.layout.label(text=line)

    _in_window(lambda: bpy.context.window_manager.popup_menu(draw, title='PSK/PSA Add-on Update', icon='ERROR'))


def _on_install_finished():
    if check.state.error:
        _show_error()
    elif _has_unsaved_work():
        _in_window(lambda: bpy.ops.psk.update_restart('INVOKE_DEFAULT'))
    else:
        _in_window(_restart)


class PSK_OT_update_check(Operator):
    bl_idname = 'psk.update_check'
    bl_label = 'Check for Updates'
    bl_description = 'Look for a newer version of this add-on on GitHub'
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return not check.is_busy() and check.state.status != 'INSTALLED'

    def execute(self, context):
        if not check.start_check():
            self.report({'WARNING'}, check.state.error)
            return {'CANCELLED'}
        return {'FINISHED'}


class PSK_OT_update_install(Operator):
    bl_idname = 'psk.update_install'
    bl_label = 'Update Now'
    bl_description = ('Download and install this version, then restart Blender. '
                      'With unsaved changes, Blender asks before it restarts')
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        update = check.state.update
        return (update is not None and update.is_compatible and check.state.status == 'IDLE'
                and not check.is_development_copy())

    def execute(self, context):
        if not bpy.app.online_access:
            self.report({'WARNING'}, 'Turn on Allow Online Access in Preferences > System')
            return {'CANCELLED'}
        check.start_install(_on_install_finished)
        return {'FINISHED'}


class PSK_OT_update_restart(Operator):
    bl_idname = 'psk.update_restart'
    bl_label = 'Restart Blender'
    bl_description = 'Restart Blender and open the current file again'
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        if not _has_unsaved_work():
            return self.execute(context)
        return context.window_manager.invoke_props_dialog(self, width=420, title='The Update Is Installed')

    def draw(self, context):
        layout = self.layout
        layout.label(text='Blender needs a restart to use the new version.')
        if bpy.app.is_job_running('RENDER'):
            layout.label(text='A render is still running and would be stopped.', icon='ERROR')
        if bpy.data.is_dirty:
            layout.label(text='This file has unsaved changes.', icon='ERROR')
            layout.operator_context = 'INVOKE_DEFAULT'
            layout.operator('wm.save_mainfile', text='Save File', icon='FILE_TICK')
        row = layout.row()
        row.template_popup_confirm(
            'psk.update_restart_now', text='Restart Without Saving' if bpy.data.is_dirty else 'Restart Now',
            cancel_text='Later', cancel_default=bpy.data.is_dirty)

    def execute(self, context):
        _restart()
        return {'FINISHED'}


class PSK_OT_update_restart_now(Operator):
    bl_idname = 'psk.update_restart_now'
    bl_label = 'Restart Now'
    bl_description = 'Restart Blender now'
    bl_options = {'INTERNAL'}

    def execute(self, context):
        _restart()
        return {'FINISHED'}


class PSK_OT_update_prompt(Operator):
    bl_idname = 'psk.update_prompt'
    bl_label = 'Add-on Update Available'
    bl_description = 'Show the available update and its patch notes'
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        update = check.state.update
        if update is None:
            return {'CANCELLED'}
        return context.window_manager.invoke_props_dialog(
            self, width=520, title=f'Unreal PSK/PSA Add-on  v{format_version(check.installed_version())} → '
                                   f'v{format_version(update.version)}')

    def draw(self, context):
        layout = self.layout
        update = check.state.update
        if update is None:
            return
        draw_notes(layout, update.notes, max_lines=18)
        skipped = user_state.get_version('skipped_version') == update.version
        row = layout.row()
        row.scale_y = 1.3
        # These buttons close the dialog, in place of its OK & Cancel.
        row.template_popup_confirm('psk.update_install', text='Update Now', icon='IMPORT',
                                   cancel_text='Close' if skipped else 'Remind Me Later')
        # Only those two can close the dialog, so Skip confirms in place.
        if skipped:
            row.label(text='Skipped', icon='CHECKMARK')
        else:
            row.operator('psk.update_skip', icon='CANCEL')
        preferences = get_preferences()
        if preferences is not None:
            layout.prop(preferences, 'show_update_popup')

    def execute(self, context):
        return {'FINISHED'}


class PSK_OT_update_skip(Operator):
    bl_idname = 'psk.update_skip'
    bl_label = 'Skip This Version'
    bl_description = "Don't show the popup for this version again. The next version will ask again"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        if check.state.update is None:
            return {'CANCELLED'}
        user_state.set_version('skipped_version', check.state.update.version)
        return {'FINISHED'}


class PSK_OT_update_clear_skipped(Operator):
    bl_idname = 'psk.update_clear_skipped'
    bl_label = 'Clear Skipped Version'
    bl_description = 'Show the popup for the skipped version again'
    bl_options = {'INTERNAL'}

    def execute(self, context):
        user_state.set_version('skipped_version', None)
        return {'FINISHED'}


class PSK_OT_update_whats_new(Operator):
    bl_idname = 'psk.update_whats_new'
    bl_label = "What's New"
    bl_description = 'Show the patch notes of the installed version'
    bl_options = {'INTERNAL'}

    _sections = []

    def invoke(self, context, event):
        cls = PSK_OT_update_whats_new
        installed = check.installed_version()
        cls._sections = prompt.take_unseen_sections() or [
            section for section in check.installed_changelog() if section.version == installed]
        return context.window_manager.invoke_props_dialog(
            self, width=520, title=f"What's New in the Unreal PSK/PSA Add-on v{format_version(installed)}")

    def draw(self, context):
        layout = self.layout
        draw_notes(layout, PSK_OT_update_whats_new._sections, max_lines=24)
        row = layout.row()
        row.operator('wm.url_open', text='Full Changelog', icon='URL').url = check.changelog_url()
        row.template_popup_confirm('', cancel_text='Close')

    def execute(self, context):
        return {'FINISHED'}


class PSK_OT_update_watch_splash(Operator):
    bl_idname = 'psk.update_watch_splash'
    bl_label = 'Watch Splash Screen'
    bl_description = 'Wait for the splash screen to close before showing an update'
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        # Every event is passed on, so this changes nothing for the user.
        if prompt.splash_is_open() and event.value == 'PRESS':
            prompt.on_press(event, context.window)
        return {'PASS_THROUGH'} if prompt.splash_is_open() else {'FINISHED', 'PASS_THROUGH'}


CLASSES = (
    PSK_OT_update_check,
    PSK_OT_update_install,
    PSK_OT_update_restart,
    PSK_OT_update_restart_now,
    PSK_OT_update_prompt,
    PSK_OT_update_skip,
    PSK_OT_update_clear_skipped,
    PSK_OT_update_whats_new,
    PSK_OT_update_watch_splash,
)
