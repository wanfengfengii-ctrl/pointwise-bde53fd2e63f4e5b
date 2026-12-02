from dataclasses import dataclass, replace

from edit.placement import (
    ClipPlacement, assert_clear_destination, destination_at, slice_placement,
)
from sources.ranges import BeatRange


class InvalidEditAction(ValueError):
    pass


@dataclass(frozen=True)
class EditAction:
    verb: str
    clip_id: str
    at: int | None = None


@dataclass(frozen=True)
class EditFact:
    revision: int
    action: EditAction
    created: tuple[str, ...]


def apply_edit_action(
    clips: tuple[ClipPlacement, ...], action: EditAction, revision: int
) -> tuple[tuple[ClipPlacement, ...], EditFact]:
    clip = next((item for item in clips if item.clip_id == action.clip_id), None)
    if clip is None:
        raise InvalidEditAction('该版无此片段')
    rest = tuple(item for item in clips if item.clip_id != clip.clip_id)
    created: tuple[str, ...] = ()
    if action.verb == 'delete':
        if action.at is not None:
            raise InvalidEditAction('删除只需要片段号')
        result = rest
    elif action.verb == 'split':
        at = action.at
        if type(at) is not int or not clip.target.start < at < clip.target.end:
            raise InvalidEditAction('必须在片段内部剪开')
        created = (f'{revision}-L', f'{revision}-R')
        left = slice_placement(clip, BeatRange(clip.target.start, at), created[0])
        right = slice_placement(clip, BeatRange(at, clip.target.end), created[1])
        result = (*rest, left, right)
    elif action.verb in ('move', 'copy'):
        if action.at is None:
            raise InvalidEditAction('请填写目标起拍')
        target = destination_at(action.at, clip.target.length)
        if action.verb == 'move':
            assert_clear_destination(clips, target, excluding=clip.clip_id)
            result = (*rest, replace(clip, target=target))
        else:
            assert_clear_destination(clips, target)
            created = (f'{revision}-C',)
            result = (*clips, replace(clip, clip_id=created[0], target=target))
    else:
        raise InvalidEditAction('未知编辑动作')
    ordered = tuple(sorted(result, key=lambda item: item.target.start))
    return ordered, EditFact(revision, action, created)
