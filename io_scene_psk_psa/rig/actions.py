"""
Which actions belong to which armature. A file can have several characters, each with its own actions.
"""
import bpy
from bpy.types import Object


def get_action_users(obj: Object) -> list:
    """The things that make the object play an action: its animation data and its NLA strips."""
    animation_data = obj.animation_data
    if animation_data is None:
        return []
    users = [animation_data] if animation_data.action is not None else []
    users.extend(strip for track in animation_data.nla_tracks for strip in track.strips if strip.action is not None)
    return users


# The armature object that an action was converted for (see `get_armature_channelbags`).
ACTION_ARMATURE_PROPERTY = 'psk_rig_armature'


def make_actions_single_user(armature_object: Object):
    """
    Gives the armature its own copy of the actions that other objects play with the same slot, because an action that is
    converted for the new bone orientation of one armature would not fit the other one anymore.
    """
    others = {(user.action, user.action_slot_handle)
              for obj in bpy.data.objects if obj is not armature_object for user in get_action_users(obj)}
    copies = {}
    for user in get_action_users(armature_object):
        action, handle = user.action, user.action_slot_handle
        if (action, handle) not in others:
            continue
        if action not in copies:
            copies[action] = action.copy()
        identifier = user.action_slot.identifier if user.action_slot is not None else None
        user.action = copies[action]
        slot = next((s for s in copies[action].slots if s.identifier == identifier), None)
        if slot is not None:
            user.action_slot = slot


def get_armature_channelbags(armature_object: Object, claim: bool = False) -> list:
    """
    The animation (channelbags) that belongs to the armature: what it plays, and what nothing plays (e.g., the other
    sequences of an imported PSA) unless it was made for another armature. The bones of different characters often have
    the same names, so the names of the animated bones do not tell whose animation it is.

    `claim` remembers that the actions belong to this armature, for changes that must not be made again for another one.
    """
    own = {(user.action, user.action_slot_handle) for user in get_action_users(armature_object)}
    others = {(user.action, user.action_slot_handle)
              for obj in bpy.data.objects if obj is not armature_object for user in get_action_users(obj)}
    other_armatures = {obj.name for obj in bpy.data.objects if obj.type == 'ARMATURE' and obj is not armature_object}
    channelbags = []
    for action in bpy.data.actions:
        if action.library is not None:
            continue
        slots = {slot.handle: slot for slot in action.slots}
        found = []
        for layer in action.layers:
            for strip in layer.strips:
                for channelbag in strip.channelbags:
                    key = (action, channelbag.slot_handle)
                    if key not in own:
                        slot = slots.get(channelbag.slot_handle)
                        if key in others or action.get(ACTION_ARMATURE_PROPERTY, armature_object.name) in other_armatures \
                                or (slot is not None and slot.name_display in other_armatures):
                            continue
                    found.append(channelbag)
        if found:
            channelbags.extend(found)
            if claim and any(f.data_path.startswith('pose.bones[') for c in found for f in c.fcurves):
                action[ACTION_ARMATURE_PROPERTY] = armature_object.name
    return channelbags
