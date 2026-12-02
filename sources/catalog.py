import sqlite3

from sources.ranges import BeatRange, validate_source_range
from sources.store import Recording, load_recording


class RecordingNotFound(LookupError):
    pass


def require_recording(db: sqlite3.Connection, recording_id: str) -> Recording:
    recording = load_recording(db, recording_id)
    if recording is None:
        raise RecordingNotFound('无此录音')
    return recording


def select_source_range(
    db: sqlite3.Connection, recording_id: str, span: BeatRange
) -> Recording:
    recording = require_recording(db, recording_id)
    validate_source_range(span, len(recording.beats))
    return recording
