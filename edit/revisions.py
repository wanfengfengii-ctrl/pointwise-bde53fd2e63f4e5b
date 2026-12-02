import sqlite3

from edit.actions import EditAction, apply_edit_action
from edit.store import DraftRevision, append_revision, edit_transaction, load_head, load_revision


class DraftNotFound(LookupError):
    pass


class RevisionNotFound(LookupError):
    pass


class StaleEdit(ValueError):
    pass


def get_revision(
    db: sqlite3.Connection, draft_id: int, number: int | None = None
) -> DraftRevision:
    if number is None:
        head = load_head(db, draft_id)
        if head is None:
            raise DraftNotFound('无此稿件')
        return head
    revision = load_revision(db, draft_id, number)
    if revision is not None:
        return revision
    if load_head(db, draft_id) is None:
        raise DraftNotFound('无此稿件')
    raise RevisionNotFound('该稿无此修订')


def apply_edit(
    db: sqlite3.Connection, draft_id: int, expected: int, action: EditAction
) -> DraftRevision:
    with edit_transaction(db):
        head = get_revision(db, draft_id)
        if head.number != expected:
            raise StaleEdit('编辑所依据的修订已过时，请打开当前稿')
        clips, fact = apply_edit_action(head.clips, action, head.number + 1)
        return append_revision(db, head, clips, fact=fact)
