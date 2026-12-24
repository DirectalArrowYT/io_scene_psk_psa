"""
Tests for the updater that need neither Blender nor a network connection: `python3 -m unittest tests/updater_test.py`.
"""
import importlib
import os
import sys
import tempfile
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ADDON = Path(__file__).resolve().parents[1] / 'io_scene_psk_psa'

# The updater package imports bpy, so load its Blender-free modules on their own.
_package = types.ModuleType('psk_updater_under_test')
_package.__path__ = [str(ADDON / 'updater')]
sys.modules[_package.__name__] = _package
changelog = importlib.import_module('psk_updater_under_test.changelog')
install = importlib.import_module('psk_updater_under_test.install')

WHEEL = 'wheels/reader.whl'


def manifest(version, addon_id='io_scene_psk_psa'):
    return f'id = "{addon_id}"\nversion = "{version}"\nwheels = ["./{WHEEL}"]\n'


OLD = {
    'blender_manifest.toml': manifest('9.5.0'),
    '__init__.py': 'old\n',
    'rig/ui.py': 'old\n',
    'gone/removed.py': 'gone in the new version\n',
    'gone/__pycache__/removed.pyc': 'cache\n',
    'rig/__pycache__/ui.pyc': 'cache\n',
}
NEW = {
    'blender_manifest.toml': manifest('9.6.0'),
    '__init__.py': 'new\n',
    'rig/ui.py': 'new\n',
    'updater/added.py': 'added\n',
}


def tree(folder):
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob('*') if path.is_file()}


class InstallTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.addon = self.base / 'extensions' / 'user_default' / 'io_scene_psk_psa'
        for name, text in OLD.items():
            path = self.addon / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        (self.base / 'download').mkdir()
        self.archive = self.base / 'download' / 'update.zip'
        self.before = tree(self.addon)

    def write_archive(self, files=None, wheel=None, folder='io_scene_psk_psa'):
        if wheel is None:
            wheel_path = self.base / 'wheel.zip'
            with zipfile.ZipFile(wheel_path, 'w') as archive:
                archive.writestr('reader.py', '')
            wheel = wheel_path.read_bytes()
        with zipfile.ZipFile(self.archive, 'w') as archive:
            archive.writestr('repo-0123abcd/README.md', 'not installed')
            for name, text in (files or NEW).items():
                archive.writestr(f'repo-0123abcd/{folder}/{name}', text)
            archive.writestr(f'repo-0123abcd/{folder}/{WHEEL}', wheel)

    def assert_refused(self, version=(9, 6, 0)):
        with self.assertRaises(install.InstallError):
            install.install_archive(self.archive, self.addon, version)
        self.assertEqual(tree(self.addon), self.before)

    def test_installs_and_removes_files(self):
        self.write_archive()
        self.assertEqual(install.install_archive(self.archive, self.addon, (9, 6, 0)), (5, 1))
        after = tree(self.addon)
        self.assertEqual(set(after), set(NEW) | {WHEEL, 'rig/__pycache__/ui.pyc'})
        for name, text in NEW.items():
            self.assertEqual(after[name], text.encode())
        self.assertFalse((self.addon / 'gone').exists())

    def test_refuses_wrong_downloads(self):
        for description, arguments in {
            'other add-on': dict(files={**NEW, 'blender_manifest.toml': manifest('9.6.0', 'other')}),
            'other version': dict(files={**NEW, 'blender_manifest.toml': manifest('9.7.0')}),
            'broken manifest': dict(files={**NEW, 'blender_manifest.toml': 'id = '}),
            'git LFS pointer as the wheel': dict(wheel=b'version https://git-lfs.github.com/spec/v1\n'),
            'no add-on folder': dict(folder='something_else'),
        }.items():
            with self.subTest(description):
                self.write_archive(**arguments)
                self.assert_refused()
                install.shutil.rmtree(self.archive.parent / 'extracted')
        self.archive.write_bytes(b'not a zip')
        self.assert_refused()

    def test_failed_copy_changes_nothing(self):
        self.write_archive()
        real_copy = install.shutil.copyfile

        def copy(source, destination):
            if Path(source).name == 'ui.py':
                raise OSError('disk full')
            return real_copy(source, destination)

        with mock.patch.object(install.shutil, 'copyfile', copy):
            self.assert_refused()

    def test_failed_rename_is_undone(self):
        self.write_archive()
        real_replace = os.replace
        # Fail at every step in turn (4 files replaced or added twice over, 1 wheel, 1 removed).
        for failing_call in range(1, 10):
            calls = 0

            def replace(source, destination):
                nonlocal calls
                calls += 1
                if calls == failing_call:
                    raise PermissionError('in use')
                return real_replace(source, destination)

            with self.subTest(failing_call), mock.patch.object(install.os, 'replace', replace):
                self.assert_refused()
                self.assertGreaterEqual(calls, failing_call)
            install.shutil.rmtree(self.archive.parent / 'extracted')

    def test_leftovers(self):
        def write(name):
            (self.addon / name).write_text(name)

        write('__init__.py' + install.OLD_SUFFIX)  # Replaced: delete the old one.
        write('rig/lost.py' + install.OLD_SUFFIX)  # The only copy left: put it back.
        write('rig/half.py' + install.NEW_SUFFIX)
        install.remove_leftovers(self.addon)
        self.assertEqual(set(tree(self.addon)), set(OLD) | {'rig/lost.py'})
        self.assertEqual((self.addon / '__init__.py').read_text(), 'old\n')

    def test_development_copies_are_never_overwritten(self):
        self.write_archive()
        self.assertFalse(install.is_development_copy(self.addon))
        # Linked into Blender's extensions folder.
        link = self.base / 'link'
        try:
            link.symlink_to(self.addon, target_is_directory=True)
        except OSError:
            pass  # Windows needs a permission for this.
        else:
            self.assertTrue(install.is_development_copy(link))
            with self.assertRaises(install.InstallError):
                install.install_archive(self.archive, link, (9, 6, 0))
        # The add-on folder of a clone; .git is a file in a worktree.
        (self.addon.parent / '.git').write_text('gitdir: elsewhere')
        self.assertTrue(install.is_development_copy(self.addon))
        self.assert_refused()


class ChangelogTest(unittest.TestCase):
    def test_versions(self):
        self.assertEqual(changelog.parse_version('9.5.0'), (9, 5, 0))
        self.assertEqual(changelog.parse_version('v9.5'), (9, 5, 0))
        self.assertLess(changelog.parse_version('9.5.0'), changelog.parse_version('9.10.0'))
        for text in ('9.5.0-beta', '', None, 9):
            self.assertIsNone(changelog.parse_version(text))

    def test_notes_between_versions(self):
        sections = changelog.parse_changelog(
            '# Changelog\n    ## 1.0.0 - an example\n\n## Unreleased\n- hidden\n\n## 9.6.0 - 2027-01-01\n- one\n'
            '  continued\n- two\n\n## 9.5.0\n- old\n\n## 9.4.0\n- older\n')
        self.assertEqual([section.version for section in sections], [(9, 6, 0), (9, 5, 0), (9, 4, 0)])
        self.assertEqual(sections[0].notes, ['one continued', 'two'])
        self.assertEqual(sections[0].heading, 'v9.6.0  (2027-01-01)')
        between = changelog.sections_between(sections, (9, 4, 0), (9, 6, 0))
        self.assertEqual([section.version for section in between], [(9, 6, 0), (9, 5, 0)])

    def test_this_version_has_notes(self):
        """A release without patch notes would show an empty popup."""
        import tomllib
        version = changelog.parse_version(tomllib.loads((ADDON / 'blender_manifest.toml').read_text())['version'])
        newest = changelog.parse_changelog((ADDON / 'CHANGELOG.md').read_text(encoding='utf-8'))[0]
        self.assertEqual(newest.version, version)
        self.assertTrue(newest.notes)


if __name__ == '__main__':
    unittest.main()
