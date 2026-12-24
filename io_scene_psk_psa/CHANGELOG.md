# Changelog

Patch notes shown by the add-on's updater. To publish a version, raise `version` in `blender_manifest.toml`, add a
section for it at the top of this list, and push both to the `master` branch on GitHub:

    ## 9.6.0 - 2027-01-15
    - One short line per change

Everyone on an older version is then offered the update. A push that keeps the version is not offered.

## 9.5.0 - 2026-12-23
- The add-on can update itself: when a newer version is out, Blender shows its patch notes on startup and you choose whether to install it. The settings are in Preferences > Add-ons.
- Animate Ready keeps the animation, including animation on NLA strips.
- Make Animate Ready, Update Rig and Remove Rig no longer change the animation of other characters in the file.
- Jaw control and lip follow on UE5 faces.
- Select Fingers buttons, and a switch for the joint helper bones.
- Fixed scale keys when resampling PSAs on import.
