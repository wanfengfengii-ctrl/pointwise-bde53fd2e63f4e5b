import json
import sqlite3
from dataclasses import asdict, dataclass

from sources.credits import NamedExcerpt, SourceCredit
from sources.ranges import BeatRange


@dataclass(frozen=True)
class Recording:
    recording_id: str
    beats: tuple[str, ...]
    credit: SourceCredit
    excerpts: tuple[NamedExcerpt, ...]


def initialize_source_schema(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS recordings (
            recording_id TEXT PRIMARY KEY,
            beats_json TEXT NOT NULL,
            credit_json TEXT NOT NULL,
            excerpts_json TEXT NOT NULL
        )
    ''')


def _decode(row: tuple) -> Recording:
    number, beats_json, credit_json, excerpts_json = row
    excerpts = tuple(
        NamedExcerpt(item['name'], BeatRange(**item['span']))
        for item in json.loads(excerpts_json)
    )
    return Recording(number, tuple(json.loads(beats_json)),
                     SourceCredit(**json.loads(credit_json)), excerpts)


def load_recording(db: sqlite3.Connection, recording_id: str) -> Recording | None:
    row = db.execute('''
        SELECT recording_id, beats_json, credit_json, excerpts_json
        FROM recordings WHERE recording_id = ?
    ''', (recording_id,)).fetchone()
    return None if row is None else _decode(row)


def insert_recording(db: sqlite3.Connection, recording: Recording) -> None:
    db.execute('''
        INSERT INTO recordings (recording_id, beats_json, credit_json, excerpts_json)
        VALUES (?, ?, ?, ?)
    ''', (recording.recording_id,
          json.dumps(recording.beats, ensure_ascii=False),
          json.dumps(asdict(recording.credit), ensure_ascii=False),
          json.dumps([asdict(item) for item in recording.excerpts], ensure_ascii=False)))


def list_recordings(db: sqlite3.Connection) -> tuple[Recording, ...]:
    rows = db.execute('''
        SELECT recording_id, beats_json, credit_json, excerpts_json
        FROM recordings ORDER BY recording_id
    ''')
    return tuple(_decode(row) for row in rows)
