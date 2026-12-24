"""Look for a newer version on GitHub, and download & install the exact commit that was found.

The network and file work runs on a worker thread. Blender's API is only used on the main thread, from timers.
"""
import shutil
import tempfile
import threading
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import bpy

from . import changelog, install

REPO = 'DirectalArrowYT/io_scene_psk_psa'
BRANCH = 'master'
ADDON_DIR = Path(__file__).parent.parent
TIMEOUT = 15


@dataclass
class Update:
    version: tuple
    commit: str
    date: str = ''
    blender_min: tuple | None = None
    notes: list = field(default_factory=list)  # ChangelogSections, newest first.

    @property
    def is_compatible(self):
        return self.blender_min is None or bpy.app.version >= self.blender_min


class State:
    """What the updater is doing; shared by the panel, the preferences and the popups."""
    status = 'IDLE'  # IDLE, CHECKING, DOWNLOADING, INSTALLING, INSTALLED
    update: Update | None = None
    checked = False  # A check has finished without an error.
    error = ''
    downloaded_bytes = 0


state = State()
_poll = None  # The timer waiting for the worker thread.


def is_busy():
    return state.status in {'CHECKING', 'DOWNLOADING', 'INSTALLING'}


def is_development_copy():
    return install.is_development_copy(ADDON_DIR)


def installed_version():
    try:
        manifest = tomllib.loads((ADDON_DIR / 'blender_manifest.toml').read_text(encoding='utf-8'))
        return changelog.parse_version(manifest.get('version'))
    except (OSError, ValueError):
        return None


def installed_changelog():
    try:
        return changelog.parse_changelog((ADDON_DIR / 'CHANGELOG.md').read_text(encoding='utf-8'))
    except OSError:
        return []


def changelog_url():
    return f'https://github.com/{REPO}/blob/{BRANCH}/{install.ADDON_ID}/CHANGELOG.md'


def _get(url, **kwargs):
    import requests  # Bundled with Blender; imported here so that it doesn't slow down startup.
    response = requests.get(url, timeout=TIMEOUT, **kwargs)
    response.raise_for_status()
    return response


def find_update(installed):
    """The Update to offer, or None when `installed` is up to date. Raises when the check fails. No Blender API."""
    commit = _get(f'https://api.github.com/repos/{REPO}/commits/{BRANCH}').json()
    sha = commit['sha']
    raw_url = f'https://raw.githubusercontent.com/{REPO}/{sha}/{install.ADDON_ID}'
    manifest = tomllib.loads(_get(f'{raw_url}/blender_manifest.toml').content.decode('utf-8'))
    version = changelog.parse_version(manifest.get('version'))
    if version is None:
        raise ValueError('the published version number could not be read')
    if version <= installed:
        return None
    try:
        sections = changelog.parse_changelog(_get(f'{raw_url}/CHANGELOG.md').content.decode('utf-8'))
    except Exception as error:  # The notes are optional.
        print(f'PSK/PSA updater: no patch notes: {error}')
        sections = []
    return Update(
        version=version,
        commit=sha,
        date=(commit.get('commit', {}).get('committer', {}).get('date') or '')[:10],
        blender_min=changelog.parse_version(manifest.get('blender_version_min')),
        notes=changelog.sections_between(sections, installed, version),
    )


def download_and_install(update):
    """Runs on the worker thread. No Blender API."""
    folder = Path(tempfile.mkdtemp(prefix='psk-psa-update-'))
    try:
        archive = folder / 'update.zip'
        # The archive of exactly the commit that was offered, not whatever the branch is at by now.
        with _get(f'https://github.com/{REPO}/archive/{update.commit}.zip', stream=True) as response:
            with open(archive, 'wb') as file:
                for chunk in response.iter_content(chunk_size=1 << 16):
                    file.write(chunk)
                    state.downloaded_bytes += len(chunk)
        state.status = 'INSTALLING'
        installed, removed = install.install_archive(archive, ADDON_DIR, update.version)
        print(f'PSK/PSA updater: installed {installed} files, removed {removed}')
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _run_in_background(work, on_done):
    """Run `work` on a thread, then `on_done(result, error)` on the main thread."""
    global _poll
    outcome = {}

    def worker():
        try:
            outcome['result'] = work()
        except Exception as error:
            outcome['error'] = error

    thread = threading.Thread(target=worker, name='psk_psa_updater', daemon=True)

    def poll():
        global _poll
        redraw()
        if thread.is_alive():
            return 0.25
        _poll = None
        on_done(outcome.get('result'), outcome.get('error'))
        redraw()
        return None

    _poll = poll
    thread.start()
    bpy.app.timers.register(poll, first_interval=0.25, persistent=True)


def _describe(error):
    if isinstance(error, install.InstallError):
        return f'The update was not installed: {error}'
    print(f'PSK/PSA updater: {error!r}')
    response = getattr(error, 'response', None)
    if response is not None and response.status_code in {403, 429}:
        return 'GitHub is limiting requests from this network. Try again in an hour'
    return 'Could not reach GitHub' if isinstance(error, OSError) else f'The update check failed: {error}'


def start_check(on_done=None):
    """Check in the background, then call `on_done()` on the main thread. False when it can't start."""
    if is_busy() or state.status == 'INSTALLED':
        return False
    installed = installed_version()
    if not bpy.app.online_access:
        state.error = 'Turn on Allow Online Access in Preferences > System'
        return False
    if installed is None:
        state.error = "This add-on's version could not be read"
        return False
    state.status = 'CHECKING'
    state.error = ''

    def done(update, error):
        state.status = 'IDLE'
        state.update = update
        state.checked = error is None
        state.error = _describe(error) if error is not None else ''
        if on_done is not None:
            on_done()

    _run_in_background(lambda: find_update(installed), done)
    return True


def start_install(on_done):
    """Download & install the offered update in the background, then call `on_done()` on the main thread."""
    update = state.update
    state.status = 'DOWNLOADING'
    state.error = ''
    state.downloaded_bytes = 0

    def done(_, error):
        state.status = 'IDLE' if error is not None else 'INSTALLED'
        state.error = _describe(error) if error is not None else ''
        on_done()

    _run_in_background(lambda: download_and_install(update), done)


def redraw():
    window_manager = bpy.context.window_manager
    for window in window_manager.windows if window_manager else ():
        for area in window.screen.areas:
            if area.type in {'VIEW_3D', 'PREFERENCES'}:
                area.tag_redraw()


def cancel():
    if _poll is not None and bpy.app.timers.is_registered(_poll):
        bpy.app.timers.unregister(_poll)
