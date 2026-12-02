import sqlite3
from dataclasses import asdict

from audition.coverage import summarize_coverage
from audition.playback import render_wave
from audition.sequence import build_sequence
from edit.revisions import get_revision
from publish.manifest import build_manifest
from publish.review import require_review
from publish.store import FrozenSample, save_frozen_sample


class EmptyTrack(ValueError):
    pass


def freeze_revision(db: sqlite3.Connection, draft_id: int, number: int) -> FrozenSample:
    revision = get_revision(db, draft_id, number)
    review = require_review(db, draft_id, number)
    sequence = build_sequence(db, revision)
    coverage = summarize_coverage(sequence)
    if coverage.occupied == 0:
        raise EmptyTrack('空轨不可冻结')
    manifest = build_manifest(db, sequence, coverage)
    return save_frozen_sample(db, review, render_wave(sequence), asdict(manifest))
