from dataclasses import dataclass
from itertools import groupby

from audition.sequence import AuditionSequence


@dataclass(frozen=True)
class CoverageSpan:
    start: int
    end: int
    state: str


@dataclass(frozen=True)
class TrackCoverage:
    length: int
    occupied: int
    spans: tuple[CoverageSpan, ...]


def summarize_coverage(sequence: AuditionSequence) -> TrackCoverage:
    spans = []
    occupied = 0
    start = 0
    for state, group in groupby(sequence.beats, key=lambda beat: beat.state):
        length = sum(1 for _ in group)
        end = start + length
        spans.append(CoverageSpan(start, end, state))
        if state != 'gap':
            occupied += length
        start = end
    return TrackCoverage(start, occupied, tuple(spans))
