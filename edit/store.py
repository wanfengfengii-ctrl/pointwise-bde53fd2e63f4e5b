import json
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from typing import Iterator

from edit.actions import EditAction, EditFact
from edit.placement import ClipPlacement
from sources.ranges import BeatRange


@dataclass(frozen=True)
class DraftRevision:
    draft_id: int
    title: str
    number: int
    clips: tuple[ClipPlacement, ...]


@dataclass(frozen=True)
class MuteRecord:
    revision: int
    viewed_revision: int
    original: BeatRange
    locations: tuple[BeatRange, ...]


def initialize_edit_schema(db: sqlite3.Connection) -> None:
    db.executescript('''
        CREATE TABLE IF NOT EXISTS drafts (
            draft_id INTEGER PRIMARY KEY,
            title TEXT NOT NULL,
            head INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS revisions (
            draft_id INTEGER NOT NULL REFERENCES drafts(draft_id),
            number INTEGER NOT NULL,
            clips_json TEXT NOT NULL,
            PRIMARY KEY (draft_id, number)
        );
        CREATE TABLE IF NOT EXISTS edit_facts (
            draft_id INTEGER NOT NULL,
            revision INTEGER NOT NULL,
            fact_json TEXT NOT NULL,
            PRIMARY KEY (draft_id, revision),
            FOREIGN KEY (draft_id, revision) REFERENCES revisions(draft_id, number)
        );
        CREATE TABLE IF NOT EXISTS mute_records (
            draft_id INTEGER NOT NULL,
            revision INTEGER NOT NULL,
            record_json TEXT NOT NULL,
            PRIMARY KEY (draft_id, revision),
            FOREIGN KEY (draft_id, revision) REFERENCES revisions(draft_id, number)
        );
    ''')


@contextmanager
def edit_transaction(db: sqlite3.Connection) -> Iterator[None]:
    db.execute('BEGIN IMMEDIATE')
    with db:
        yield


def _clips_json(clips: tuple[ClipPlacement, ...]) -> str:
    return json.dumps([asdict(clip) for clip in clips], ensure_ascii=False)


def _read_placement(item: dict) -> ClipPlacement:
    return ClipPlacement(item['clip_id'], item['recording_id'],
                         BeatRange(**item['source']), BeatRange(**item['target']),
                         tuple(BeatRange(**span) for span in item['muted']))


def _revision(row: tuple | None) -> DraftRevision | None:
    if row is None:
        return None
    draft_id, title, number, clips_json = row
    clips = tuple(_read_placement(item) for item in json.loads(clips_json))
    return DraftRevision(draft_id, title, number, clips)


def create_draft_record(db: sqlite3.Connection, title: str, clip: ClipPlacement) -> DraftRevision:
    with edit_transaction(db):
        cursor = db.execute('INSERT INTO drafts (title, head) VALUES (?, 1)', (title,))
        draft_id = cursor.lastrowid
        clips = (clip,)
        db.execute('INSERT INTO revisions VALUES (?, 1, ?)', (draft_id, _clips_json(clips)))
    return DraftRevision(draft_id, title, 1, clips)


def load_head(db: sqlite3.Connection, draft_id: int) -> DraftRevision | None:
    row = db.execute('''
        SELECT d.draft_id, d.title, r.number, r.clips_json
        FROM drafts AS d JOIN revisions AS r
          ON r.draft_id = d.draft_id AND r.number = d.head
        WHERE d.draft_id = ?
    ''', (draft_id,)).fetchone()
    return _revision(row)


def load_revision(db: sqlite3.Connection, draft_id: int, number: int) -> DraftRevision | None:
    row = db.execute('''
        SELECT d.draft_id, d.title, r.number, r.clips_json
        FROM drafts AS d JOIN revisions AS r ON r.draft_id = d.draft_id
        WHERE d.draft_id = ? AND r.number = ?
    ''', (draft_id, number)).fetchone()
    return _revision(row)


def list_drafts(db: sqlite3.Connection) -> tuple[tuple[int, str, int], ...]:
    return tuple(db.execute('SELECT draft_id, title, head FROM drafts ORDER BY draft_id'))


def list_edit_facts(
    db: sqlite3.Connection, draft_id: int, after: int = 0, through: int | None = None
) -> tuple[EditFact, ...]:
    rows = db.execute('''
        SELECT revision, fact_json FROM edit_facts
        WHERE draft_id = ? AND revision > ? AND (? IS NULL OR revision <= ?)
        ORDER BY revision
    ''', (draft_id, after, through, through))
    facts = []
    for number, encoded in rows:
        body = json.loads(encoded)
        facts.append(EditFact(number, EditAction(**body['action']), tuple(body['created'])))
    return tuple(facts)


def list_mute_records(db: sqlite3.Connection, draft_id: int) -> tuple[MuteRecord, ...]:
    rows = db.execute('''
        SELECT revision, record_json FROM mute_records WHERE draft_id = ? ORDER BY revision
    ''', (draft_id,))
    records = []
    for number, encoded in rows:
        body = json.loads(encoded)
        records.append(MuteRecord(number, body['viewed_revision'], BeatRange(**body['original']),
                                  tuple(BeatRange(**span) for span in body['locations'])))
    return tuple(records)


def append_revision(
    db: sqlite3.Connection,
    head: DraftRevision,
    clips: tuple[ClipPlacement, ...],
    *,
    fact: EditFact | None = None,
    mute: MuteRecord | None = None,
) -> DraftRevision:
    if not db.in_transaction:
        raise RuntimeError('追加修订需要持有写事务')
    event = fact if fact is not None else mute
    number = head.number + 1
    if (fact is None) == (mute is None) or event.revision != number:
        raise ValueError('新修订需要且只需要一条对应的业务记录')
    draft_id = head.draft_id
    cursor = db.execute('UPDATE drafts SET head = ? WHERE draft_id = ? AND head = ?',
                        (number, draft_id, head.number))
    if cursor.rowcount != 1:
        raise RuntimeError('稿头与事务所读版本不一致')
    db.execute('INSERT INTO revisions VALUES (?, ?, ?)', (draft_id, number, _clips_json(clips)))
    encoded = json.dumps(asdict(event), ensure_ascii=False)
    if fact is not None:
        db.execute('INSERT INTO edit_facts VALUES (?, ?, ?)', (draft_id, number, encoded))
    else:
        db.execute('INSERT INTO mute_records VALUES (?, ?, ?)', (draft_id, number, encoded))
    return DraftRevision(draft_id, head.title, number, clips)
