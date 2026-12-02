import json
import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True)
class ReviewRecord:
    draft_id: int
    revision: int


@dataclass(frozen=True)
class FrozenSample:
    receipt: str
    draft_id: int
    revision: int
    audio: bytes
    manifest: dict


def initialize_publish_schema(db: sqlite3.Connection) -> None:
    db.executescript('''
        CREATE TABLE IF NOT EXISTS reviews (
            draft_id INTEGER NOT NULL,
            revision INTEGER NOT NULL,
            PRIMARY KEY (draft_id, revision),
            FOREIGN KEY (draft_id, revision) REFERENCES revisions(draft_id, number)
        );
        CREATE TABLE IF NOT EXISTS frozen_samples (
            serial INTEGER PRIMARY KEY,
            draft_id INTEGER NOT NULL,
            revision INTEGER NOT NULL,
            audio BLOB NOT NULL,
            manifest_json TEXT NOT NULL,
            FOREIGN KEY (draft_id, revision) REFERENCES reviews(draft_id, revision)
        );
    ''')


def load_review(db: sqlite3.Connection, draft_id: int, revision: int) -> ReviewRecord | None:
    row = db.execute('SELECT draft_id, revision FROM reviews WHERE draft_id = ? AND revision = ?',
                     (draft_id, revision)).fetchone()
    return None if row is None else ReviewRecord(*row)


def save_review(db: sqlite3.Connection, record: ReviewRecord) -> ReviewRecord:
    with db:
        db.execute('INSERT INTO reviews VALUES (?, ?) ON CONFLICT (draft_id, revision) DO NOTHING',
                   (record.draft_id, record.revision))
    return record


def _receipt(serial: int) -> str:
    return f'F{serial:06d}'


def save_frozen_sample(
    db: sqlite3.Connection, record: ReviewRecord, audio: bytes, manifest: dict
) -> FrozenSample:
    payload = json.dumps(manifest, ensure_ascii=False, separators=(',', ':'))
    with db:
        cursor = db.execute('''
            INSERT INTO frozen_samples (draft_id, revision, audio, manifest_json) VALUES (?, ?, ?, ?)
        ''', (record.draft_id, record.revision, audio, payload))
        serial = cursor.lastrowid
    return FrozenSample(_receipt(serial), record.draft_id, record.revision, audio, json.loads(payload))


def load_frozen_sample(db: sqlite3.Connection, receipt: str) -> FrozenSample | None:
    digits = receipt[1:]
    if not receipt.startswith('F') or not 6 <= len(digits) <= 19:
        return None
    if not digits.isascii() or not digits.isdecimal():
        return None
    serial = int(digits)
    if not 0 < serial <= 2**63 - 1 or _receipt(serial) != receipt:
        return None
    row = db.execute('''
        SELECT draft_id, revision, audio, manifest_json FROM frozen_samples WHERE serial = ?
    ''', (serial,)).fetchone()
    if row is None:
        return None
    draft_id, revision, audio, manifest = row
    return FrozenSample(receipt, draft_id, revision, audio, json.loads(manifest))
