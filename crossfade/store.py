"""叠化校样的 SQLite 持久化：校样号、所见版本（view）、听样令牌（heard）与逐窗确认。"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass


def initialize_crossfade_schema(db: sqlite3.Connection) -> None:
    db.executescript('''
        CREATE TABLE IF NOT EXISTS crossfade_proofs (
            serial INTEGER PRIMARY KEY,
            proof_id TEXT NOT NULL DEFAULT '',
            draft_id INTEGER NOT NULL REFERENCES drafts(draft_id),
            revision INTEGER NOT NULL,
            current_seq INTEGER NOT NULL DEFAULT 1,
            receipt TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE(proof_id)
        );
        CREATE TABLE IF NOT EXISTS crossfade_views (
            proof_id TEXT NOT NULL,
            seq INTEGER NOT NULL,
            overlap1 INTEGER NOT NULL,
            overlap2 INTEGER NOT NULL,
            PRIMARY KEY (proof_id, seq)
        );
        CREATE TABLE IF NOT EXISTS crossfade_hearings (
            token TEXT PRIMARY KEY,
            proof_id TEXT NOT NULL,
            view_seq INTEGER NOT NULL,
            window INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS crossfade_confirmations (
            proof_id TEXT NOT NULL,
            window INTEGER NOT NULL CHECK (window IN (1, 2)),
            heard TEXT NOT NULL,
            view_seq INTEGER NOT NULL,
            start INTEGER NOT NULL,
            end INTEGER NOT NULL,
            audio_sha256 TEXT NOT NULL,
            snapshot_json TEXT NOT NULL,
            confirmed_at TEXT NOT NULL DEFAULT (datetime('now')),
            PRIMARY KEY (proof_id, window)
        );
    ''')


@dataclass(frozen=True)
class CrossfadeProof:
    serial: int
    proof_id: str
    draft_id: int
    revision: int
    current_seq: int
    receipt: str | None


@dataclass(frozen=True)
class CrossfadeView:
    proof_id: str
    seq: int
    overlap1: int
    overlap2: int


@dataclass(frozen=True)
class Hearing:
    token: str
    proof_id: str
    view_seq: int
    window: int


@dataclass(frozen=True)
class Confirmation:
    proof_id: str
    window: int
    heard: str
    view_seq: int
    start: int
    end: int
    audio_sha256: str
    snapshot: tuple  # (start, end, contributions_slice)


def proof_identity(serial: int) -> str:
    return f'X{serial:06d}'


def hearing_token(proof_id: str, view_seq: int, window: int) -> str:
    return f'{proof_id}-v{view_seq}-w{window}'


def view_token(seq: int) -> str:
    return f'V{seq}'


def parse_view_token(raw: str) -> int:
    """解析 V<n> 形式的 view 标识；非法抛 ValueError。"""
    if not isinstance(raw, str) or len(raw) < 2 or raw[0] != 'V' or not raw[1:].isascii() \
            or not raw[1:].isdecimal():
        raise ValueError('view 标识格式错误')
    return int(raw[1:])


def create_proof_record(
    db: sqlite3.Connection, draft_id: int, revision: int, overlap1: int, overlap2: int
) -> CrossfadeProof:
    db.execute('BEGIN IMMEDIATE')
    with db:
        cursor = db.execute(
            'INSERT INTO crossfade_proofs (draft_id, revision, current_seq) VALUES (?, ?, 1)',
            (draft_id, revision),
        )
        serial = cursor.lastrowid
        proof_id = proof_identity(serial)
        db.execute('UPDATE crossfade_proofs SET proof_id = ? WHERE serial = ?',
                   (proof_id, serial))
        db.execute('INSERT INTO crossfade_views (proof_id, seq, overlap1, overlap2) VALUES (?, 1, ?, ?)',
                   (proof_id, overlap1, overlap2))
        for window in (1, 2):
            token = hearing_token(proof_id, 1, window)
            db.execute(
                'INSERT INTO crossfade_hearings (token, proof_id, view_seq, window) VALUES (?, ?, 1, ?)',
                (token, proof_id, window),
            )
    return get_proof(db, proof_id)  # type: ignore[return-value]


def _proof(row: tuple | None) -> CrossfadeProof | None:
    if row is None:
        return None
    serial, proof_id, draft_id, revision, current_seq, receipt = row
    return CrossfadeProof(serial, proof_id, draft_id, revision, current_seq, receipt)


def get_proof(db: sqlite3.Connection, proof_id: str) -> CrossfadeProof | None:
    row = db.execute(
        'SELECT serial, proof_id, draft_id, revision, current_seq, receipt '
        'FROM crossfade_proofs WHERE proof_id = ?', (proof_id,),
    ).fetchone()
    return _proof(row)


def get_proof_by_serial(db: sqlite3.Connection, serial: int) -> CrossfadeProof | None:
    row = db.execute(
        'SELECT serial, proof_id, draft_id, revision, current_seq, receipt '
        'FROM crossfade_proofs WHERE serial = ?', (serial,),
    ).fetchone()
    return _proof(row)


def list_proofs_for_draft(db: sqlite3.Connection, draft_id: int) -> tuple[CrossfadeProof, ...]:
    rows = db.execute(
        'SELECT serial, proof_id, draft_id, revision, current_seq, receipt '
        'FROM crossfade_proofs WHERE draft_id = ? ORDER BY serial', (draft_id,),
    ).fetchall()
    return tuple(_proof(row) for row in rows)


def get_view(db: sqlite3.Connection, proof_id: str, seq: int) -> CrossfadeView | None:
    row = db.execute(
        'SELECT proof_id, seq, overlap1, overlap2 FROM crossfade_views '
        'WHERE proof_id = ? AND seq = ?', (proof_id, seq),
    ).fetchone()
    return None if row is None else CrossfadeView(*row)


def append_view(
    db: sqlite3.Connection, proof: CrossfadeProof, overlap1: int, overlap2: int
) -> CrossfadeView:
    seq = proof.current_seq + 1
    db.execute('BEGIN IMMEDIATE')
    with db:
        db.execute(
            'INSERT INTO crossfade_views (proof_id, seq, overlap1, overlap2) VALUES (?, ?, ?, ?)',
            (proof.proof_id, seq, overlap1, overlap2),
        )
        for window in (1, 2):
            token = hearing_token(proof.proof_id, seq, window)
            db.execute(
                'INSERT INTO crossfade_hearings (token, proof_id, view_seq, window) '
                'VALUES (?, ?, ?, ?)', (token, proof.proof_id, seq, window),
            )
        cursor = db.execute(
            'UPDATE crossfade_proofs SET current_seq = ? WHERE proof_id = ? AND current_seq = ?',
            (seq, proof.proof_id, proof.current_seq),
        )
        if cursor.rowcount != 1:
            raise RuntimeError('校样版本更新冲突')
    return CrossfadeView(proof.proof_id, seq, overlap1, overlap2)


def get_hearing(db: sqlite3.Connection, token: str) -> Hearing | None:
    if not token:
        return None
    row = db.execute(
        'SELECT token, proof_id, view_seq, window FROM crossfade_hearings WHERE token = ?',
        (token,),
    ).fetchone()
    return None if row is None else Hearing(*row)


def get_confirmation(db: sqlite3.Connection, proof_id: str, window: int) -> Confirmation | None:
    row = db.execute(
        'SELECT proof_id, window, heard, view_seq, start, end, audio_sha256, snapshot_json '
        'FROM crossfade_confirmations WHERE proof_id = ? AND window = ?',
        (proof_id, window),
    ).fetchone()
    if row is None:
        return None
    proof_id_, window_, heard, view_seq, start, end, audio_sha, snapshot_json = row
    snapshot = json.loads(snapshot_json)
    return Confirmation(proof_id_, window_, heard, view_seq, start, end, audio_sha,
                        (snapshot['start'], snapshot['end'], snapshot['contributions']))


def list_confirmations(db: sqlite3.Connection, proof_id: str) -> tuple[Confirmation, ...]:
    rows = db.execute(
        'SELECT proof_id, window, heard, view_seq, start, end, audio_sha256, snapshot_json '
        'FROM crossfade_confirmations WHERE proof_id = ? ORDER BY window', (proof_id,),
    ).fetchall()
    result = []
    for row in rows:
        proof_id_, window_, heard, view_seq, start, end, audio_sha, snapshot_json = row
        snapshot = json.loads(snapshot_json)
        result.append(Confirmation(proof_id_, window_, heard, view_seq, start, end, audio_sha,
                                   (snapshot['start'], snapshot['end'], snapshot['contributions'])))
    return tuple(result)


def save_confirmation(db: sqlite3.Connection, confirmation: Confirmation) -> None:
    snapshot = {
        'start': confirmation.start,
        'end': confirmation.end,
        'contributions': confirmation.snapshot[2],
    }
    db.execute('BEGIN IMMEDIATE')
    with db:
        db.execute('''
            INSERT INTO crossfade_confirmations
                (proof_id, window, heard, view_seq, start, end, audio_sha256, snapshot_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(proof_id, window) DO UPDATE SET
                heard = excluded.heard, view_seq = excluded.view_seq,
                start = excluded.start, end = excluded.end,
                audio_sha256 = excluded.audio_sha256, snapshot_json = excluded.snapshot_json
        ''', (confirmation.proof_id, confirmation.window, confirmation.heard,
              confirmation.view_seq, confirmation.start, confirmation.end,
              confirmation.audio_sha256, json.dumps(snapshot, ensure_ascii=False, separators=(',', ':'))))


def set_proof_receipt(db: sqlite3.Connection, proof_id: str, receipt: str) -> None:
    db.execute('BEGIN IMMEDIATE')
    with db:
        db.execute('UPDATE crossfade_proofs SET receipt = ? WHERE proof_id = ?',
                   (receipt, proof_id))
