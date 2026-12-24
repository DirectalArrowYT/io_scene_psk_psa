"""Install a downloaded update over the add-on folder, all or nothing.

No Blender API here, so it can run off the main thread and be tested outside Blender.

The folder isn't swapped whole, because Windows won't rename a folder that has open files. Instead each file is copied
in beside its destination first (nothing has changed if that fails), then the old files are renamed aside and the new
ones into place. If any rename fails, every rename is undone.
"""
import os
import shutil
import tomllib
import zipfile
from pathlib import Path

from .changelog import format_version, parse_version

ADDON_ID = 'io_scene_psk_psa'
NEW_SUFFIX = '.psk-update-new'
OLD_SUFFIX = '.psk-update-old'

# Left alone in the installed folder, and never installed from the archive.
PROTECTED_NAMES = {'.git', '.venv', '__pycache__', '.DS_Store', 'Thumbs.db'}


class InstallError(Exception):
    """The update was not installed; the add-on folder is as it was."""


def is_development_copy(addon_dir: Path) -> bool:
    """True when the add-on runs from a git checkout (or a link to one), which an update must never overwrite."""
    addon_dir = Path(addon_dir)
    if addon_dir.is_symlink():
        return True
    real = addon_dir.resolve()
    return (real / '.git').exists() or (real.parent / '.git').exists()


def _files(folder: Path) -> set[Path]:
    found = set()
    for root, dirs, files in os.walk(folder):
        dirs[:] = [name for name in dirs if name not in PROTECTED_NAMES]
        for name in files:
            if name not in PROTECTED_NAMES and not name.endswith(('.pyc', NEW_SUFFIX, OLD_SUFFIX)):
                found.add((Path(root) / name).relative_to(folder))
    return found


def _with_suffix(path: Path, suffix: str) -> Path:
    return path.with_name(path.name + suffix)


def _find_addon(extract_dir: Path, version: tuple) -> Path:
    """The add-on folder inside an extracted GitHub source zip, once it has been checked."""
    entries = list(extract_dir.iterdir())
    if len(entries) != 1 or not (entries[0] / ADDON_ID).is_dir():
        raise InstallError('the download does not contain the add-on')
    root = entries[0] / ADDON_ID
    try:
        manifest = tomllib.loads((root / 'blender_manifest.toml').read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise InstallError(f'the download has no readable manifest: {error}') from error
    if manifest.get('id') != ADDON_ID or not (root / '__init__.py').is_file():
        raise InstallError('the download is not this add-on')
    if parse_version(manifest.get('version')) != version:
        raise InstallError(f'the download is not version {format_version(version)}')
    for wheel in manifest.get('wheels', []):
        # Without its wheel the add-on can't start (e.g. a git LFS pointer in place of the file).
        if not zipfile.is_zipfile(root / wheel):
            raise InstallError(f'the download is missing {Path(wheel).name}')
    return root


def install_archive(archive: Path, addon_dir: Path, version: tuple) -> tuple[int, int]:
    """Install `version` of the add-on from `archive` (a GitHub source zip) over `addon_dir`.

    Returns (files installed, files removed). Raises InstallError, with the folder unchanged, if anything goes wrong.
    """
    archive, addon_dir = Path(archive), Path(addon_dir)
    if is_development_copy(addon_dir):
        raise InstallError('this is a development copy (a git checkout); update it with git')

    extract_dir = archive.parent / 'extracted'
    try:
        with zipfile.ZipFile(archive) as zipped:
            zipped.extractall(extract_dir)
    except (OSError, zipfile.BadZipFile) as error:
        raise InstallError(f'could not open the download: {error}') from error
    root = _find_addon(extract_dir, version)

    incoming = _files(root)
    removed = _files(addon_dir) - incoming

    # 1. Copy every new file in beside its destination. The old files are untouched.
    staged: list[Path] = []
    try:
        for relative in sorted(incoming):
            destination = addon_dir / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            staged_path = _with_suffix(destination, NEW_SUFFIX)
            staged.append(staged_path)
            shutil.copyfile(root / relative, staged_path)
    except OSError as error:
        _discard(staged)
        _remove_empty_folders(addon_dir)
        raise InstallError(f'could not copy the update into place: {error}') from error

    # 2. Rename the old files aside and the new ones in, undoing it all if any rename fails.
    done: list[tuple[str, Path]] = []
    try:
        for relative in sorted(incoming):
            destination = addon_dir / relative
            if destination.exists():
                os.replace(destination, _with_suffix(destination, OLD_SUFFIX))
                done.append(('aside', destination))
            os.replace(_with_suffix(destination, NEW_SUFFIX), destination)
            done.append(('placed', destination))
        for relative in sorted(removed):
            destination = addon_dir / relative
            os.replace(destination, _with_suffix(destination, OLD_SUFFIX))
            done.append(('aside', destination))
    except OSError as error:
        stuck = []
        for action, destination in reversed(done):
            try:
                if action == 'placed':
                    os.replace(destination, _with_suffix(destination, NEW_SUFFIX))
                else:
                    os.replace(_with_suffix(destination, OLD_SUFFIX), destination)
            except OSError:
                stuck.append(destination.name)
        _discard(staged)
        _remove_empty_folders(addon_dir)
        if stuck:
            raise InstallError(f'could not replace the files, and could not put these back: {", ".join(stuck)}. '
                               'Install the add-on again from a zip') from error
        raise InstallError(f'could not replace the files, so none were changed: {error}') from error

    # 3. The old files can go now.
    remove_leftovers(addon_dir, restore_missing=False)
    _remove_empty_folders(addon_dir)
    return len(incoming), len(removed)


def _discard(paths: list[Path]) -> None:
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def remove_leftovers(addon_dir: Path, restore_missing: bool = True) -> None:
    """Clean up the files an update set aside.

    An old file whose original is missing is put back rather than deleted, in case an update was cut short (e.g. by a
    power cut). `restore_missing` is off right after a finished update, where those are the files it removed.
    """
    for root, dirs, files in os.walk(addon_dir):
        dirs[:] = [name for name in dirs if name not in PROTECTED_NAMES]
        for name in files:
            path = Path(root) / name
            if name.endswith(NEW_SUFFIX):
                _discard([path])
            elif name.endswith(OLD_SUFFIX):
                original = path.with_name(name[:-len(OLD_SUFFIX)])
                if restore_missing and not original.exists():
                    try:
                        os.replace(path, original)
                    except OSError:
                        pass
                else:
                    _discard([path])


def _remove_empty_folders(addon_dir: Path) -> None:
    for root, dirs, files in os.walk(addon_dir, topdown=False):
        path = Path(root)
        if path == addon_dir or any(part in PROTECTED_NAMES for part in path.relative_to(addon_dir).parts):
            continue
        try:
            if set(os.listdir(path)) <= {'__pycache__'}:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass
