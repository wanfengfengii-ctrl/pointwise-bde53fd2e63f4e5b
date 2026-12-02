import sqlite3

from edit.revisions import get_revision
from publish.store import ReviewRecord, load_review, save_review


class UnreviewedRevision(ValueError):
    pass


def confirm_review(db: sqlite3.Connection, draft_id: int, number: int) -> ReviewRecord:
    revision = get_revision(db, draft_id, number)
    return save_review(db, ReviewRecord(revision.draft_id, revision.number))


def require_review(db: sqlite3.Connection, draft_id: int, number: int) -> ReviewRecord:
    record = load_review(db, draft_id, number)
    if record is None:
        raise UnreviewedRevision('该修订尚未审核')
    return record
