"""The startup check: "What's New" once after an update, and a popup when a newer version is out.

A dialog opened over the splash screen competes with it for clicks, so both wait until the splash has been dismissed.
Blender doesn't say whether the splash is open. It is drawn by two Python menus, so a draw hook sees it appear, and a
pass-through operator sees the key or click that dismisses it.
"""
import bpy

from . import check, user_state
from .changelog import sections_between

SPLASH_MENUS = ('WM_MT_splash', 'WM_MT_splash_quick_setup')
# Half the splash screen's size at UI scale 1. A click inside it doesn't dismiss it.
SPLASH_HALF_SIZE = (248, 230)

_splash_open = False
_queue = []  # Functions that open a dialog, waiting for their turn.
_unseen_sections = []


def splash_is_open():
    return _splash_open


def on_press(event, window):
    global _splash_open
    scale = bpy.context.preferences.system.ui_scale or 1.0
    is_inside = (abs(event.mouse_x - window.width / 2) <= SPLASH_HALF_SIZE[0] * scale
                 and abs(event.mouse_y - window.height / 2) <= SPLASH_HALF_SIZE[1] * scale)
    if event.type == 'ESC' or (event.type in {'LEFTMOUSE', 'RIGHTMOUSE', 'MIDDLEMOUSE'} and not is_inside):
        _splash_open = False


def _invoke(operator):
    window = bpy.context.window_manager.windows[0]
    with bpy.context.temp_override(window=window, screen=window.screen):
        operator('INVOKE_DEFAULT')


def _watch_splash():
    if not bpy.context.window_manager.windows:
        return 0.2
    _invoke(bpy.ops.psk.update_watch_splash)
    return None


def _splash_drawn(menu, context):
    global _splash_open
    if not _splash_open:
        _splash_open = True
        # Drawing must not start operators, so that happens in a timer.
        bpy.app.timers.register(_watch_splash, first_interval=0.0)


@bpy.app.handlers.persistent
def _load_post(*_):
    # Opening a file closes the splash.
    global _splash_open
    _splash_open = False


def _remove_splash_hooks():
    for name in SPLASH_MENUS:
        menu = getattr(bpy.types, name, None)
        if menu is not None:
            menu.remove(_splash_drawn)
    if _load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_load_post)


def _show_next():
    if _splash_open or not bpy.context.window_manager.windows:
        return 0.5
    if _queue:
        _invoke(_queue.pop(0))
    return None


def _show(operator):
    _queue.append(operator)
    if not bpy.app.timers.is_registered(_show_next):
        bpy.app.timers.register(_show_next, first_interval=0.1, persistent=True)


def take_unseen_sections():
    sections = list(_unseen_sections)
    _unseen_sections.clear()
    return sections


def _find_unseen_sections():
    """The patch notes since the version that was last run. The first run only remembers the version."""
    installed = check.installed_version()
    if installed is None:
        return []
    last = user_state.get_version('last_version')
    if last != installed:
        user_state.set_version('last_version', installed)
    if last is None or last >= installed:
        return []
    return sections_between(check.installed_changelog(), last, installed)


def should_offer_update():
    update = check.state.update
    return (update is not None and update.is_compatible and not check.is_development_copy()
            and user_state.get_version('skipped_version') != update.version)


def _on_checked():
    if should_offer_update():
        _show(bpy.ops.psk.update_prompt)


def _startup():
    from .ui import get_preferences
    preferences = get_preferences()
    if preferences is not None and not preferences.show_update_popup:
        return None
    _unseen_sections[:] = _find_unseen_sections()
    if _unseen_sections:
        # Just updated, so the next check can wait until the next start.
        _show(bpy.ops.psk.update_whats_new)
    elif bpy.app.online_access:
        check.start_check(on_done=_on_checked)
    return None


def register():
    if bpy.app.background:
        return
    for name in SPLASH_MENUS:
        menu = getattr(bpy.types, name, None)
        if menu is not None:
            menu.append(_splash_drawn)
    bpy.app.handlers.load_post.append(_load_post)
    # Late enough for the splash screen to have been drawn.
    bpy.app.timers.register(_startup, first_interval=3.0, persistent=True)


def unregister():
    global _splash_open
    _splash_open = False
    _queue.clear()
    if not bpy.app.background:
        _remove_splash_hooks()
    for timer in (_startup, _show_next, _watch_splash):
        if bpy.app.timers.is_registered(timer):
            bpy.app.timers.unregister(timer)
