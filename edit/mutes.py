import sqlite3
from dataclasses import dataclass, replace

from edit.revisions import get_revision
from edit.store import DraftRevision, MuteRecord, append_revision, edit_transaction, list_edit_facts
from sources.ranges import BeatRange, coalesce


class IncompleteSelection(ValueError):
    def __init__(self) -> None:
        super().__init__('原选区不完整')


@dataclass(frozen=True)
class MuteOutcome:
    revision: DraftRevision
    record: MuteRecord


def _selection_in_source_coordinates(
    viewed: DraftRevision, selection: BeatRange
) -> dict[str, BeatRange]:
    windows = {}
    covered = 0
    for clip in viewed.clips:
        overlap = clip.target.intersection(selection)
        if overlap is not None:
            windows[clip.clip_id] = clip.target_to_source(overlap)
            covered += overlap.length
    if covered != selection.length:
        raise IncompleteSelection()
    return windows


def _follow_edits(
    db: sqlite3.Connection,
    viewed: DraftRevision,
    head: DraftRevision,
    windows: dict[str, BeatRange],
) -> None:
    facts = list_edit_facts(db, viewed.draft_id, after=viewed.number, through=head.number)
    for fact in facts:
        edited = fact.action.clip_id
        if edited not in windows:
            continue
        if fact.action.verb == 'delete':
            raise IncompleteSelection()
        if fact.action.verb == 'split':
            selected = windows.pop(edited)
            children = set(fact.created)
            after = get_revision(db, viewed.draft_id, fact.revision)
            for clip in after.clips:
                if clip.clip_id in children:
                    inherited = selected.intersection(clip.source)
                    if inherited is not None:
                        windows[clip.clip_id] = inherited


def apply_mute(
    db: sqlite3.Connection, draft_id: int, viewed_revision: int, start: int, end: int
) -> MuteOutcome:
    original = BeatRange(start, end)
    with edit_transaction(db):
        head = get_revision(db, draft_id)
        viewed = get_revision(db, draft_id, viewed_revision)
        windows = _selection_in_source_coordinates(viewed, original)
        _follow_edits(db, viewed, head, windows)
        locations = []
        clips = []
        for clip in head.clips:
            selected = windows.get(clip.clip_id)
            if selected is not None:
                if not clip.source.encloses(selected):
                    raise IncompleteSelection()
                locations.append(clip.source_to_target(selected))
                clip = replace(clip, muted=coalesce((*clip.muted, selected)))
            clips.append(clip)
        if sum(span.length for span in locations) != original.length:
            raise IncompleteSelection()
        record = MuteRecord(head.number + 1, viewed_revision, original, coalesce(locations))
        updated = append_revision(db, head, tuple(clips), mute=record)
        return MuteOutcome(updated, record)
