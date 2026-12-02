import sqlite3
from dataclasses import dataclass

from audition.coverage import CoverageSpan, TrackCoverage, summarize_coverage
from audition.cues import ProvenanceCue, build_cues
from audition.sequence import AuditionSequence


@dataclass(frozen=True)
class SourceManifest:
    draft_id: int
    revision: int
    length: int
    occupied: int
    spans: tuple[CoverageSpan, ...]
    cues: tuple[ProvenanceCue, ...]


def build_manifest(
    db: sqlite3.Connection, sequence: AuditionSequence, coverage: TrackCoverage | None = None
) -> SourceManifest:
    if coverage is None:
        coverage = summarize_coverage(sequence)
    return SourceManifest(sequence.draft_id, sequence.revision, coverage.length, coverage.occupied,
                          coverage.spans, build_cues(db, sequence))
