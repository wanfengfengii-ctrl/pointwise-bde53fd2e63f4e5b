import sqlite3
from typing import Iterable

from sources.credits import NamedExcerpt, SourceCredit, validate_credits
from sources.store import Recording, insert_recording, load_recording


class RecordingConflict(ValueError):
    pass


class EmptyRecording(ValueError):
    pass


def register_recording(
    db: sqlite3.Connection,
    recording_id: str,
    beats: Iterable[str],
    credit: SourceCredit,
    excerpts: Iterable[NamedExcerpt] = (),
) -> Recording:
    if not isinstance(recording_id, str) or not recording_id.strip():
        raise ValueError('录音号不能为空')
    if isinstance(beats, str):
        raise ValueError('请逐拍提供录音内容')
    values = tuple(beats)
    if not values:
        raise EmptyRecording('录音至少需要一拍')
    if any(not isinstance(value, str) or not value.strip() for value in values):
        raise ValueError('每拍必须有可辨认的内容')
    named = tuple(excerpts)
    validate_credits(credit, named, len(values))
    incoming = Recording(recording_id, values, credit, named)

    db.execute('BEGIN IMMEDIATE')
    with db:
        previous = load_recording(db, recording_id)
        if previous is None:
            insert_recording(db, incoming)
            return incoming
        if previous != incoming:
            raise RecordingConflict('该录音号已登记了不同资料')
        return previous
