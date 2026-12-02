import sqlite3

from publish.store import FrozenSample, load_frozen_sample


class ReceiptNotFound(LookupError):
    pass


def read_frozen_sample(db: sqlite3.Connection, receipt: str) -> FrozenSample:
    sample = load_frozen_sample(db, receipt)
    if sample is None:
        raise ReceiptNotFound('无此固定件')
    return sample
