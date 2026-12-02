import sqlite3

from edit.placement import ClipPlacement, destination_at
from edit.store import DraftRevision, create_draft_record
from sources.catalog import select_source_range
from sources.ranges import BeatRange


def create_draft(
    db: sqlite3.Connection, title: str, recording_id: str, source: BeatRange, target_start: int
) -> DraftRevision:
    if not isinstance(title, str) or not title.strip():
        raise ValueError('稿名不能为空')
    select_source_range(db, recording_id, source)
    target = destination_at(target_start, source.length)
    clip = ClipPlacement('1-A', recording_id, source, target)
    return create_draft_record(db, title, clip)
