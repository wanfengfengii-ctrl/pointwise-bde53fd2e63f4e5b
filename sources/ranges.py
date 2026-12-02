from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


class SourceRangeError(ValueError):
    pass


@dataclass(frozen=True, order=True)
class BeatRange:
    start: int
    end: int

    def __post_init__(self) -> None:
        if type(self.start) is not int or type(self.end) is not int:
            raise SourceRangeError('起止拍必须是整数')
        if self.start < 0 or self.end <= self.start:
            raise SourceRangeError('区间必须从非负拍开始，且止拍大于起拍')

    @property
    def length(self) -> int:
        return self.end - self.start

    def overlaps(self, other: BeatRange) -> bool:
        return self.start < other.end and other.start < self.end

    def intersection(self, other: BeatRange) -> BeatRange | None:
        if self.overlaps(other):
            return BeatRange(max(self.start, other.start), min(self.end, other.end))
        return None

    def translated(self, delta: int) -> BeatRange:
        return BeatRange(self.start + delta, self.end + delta)

    def contains(self, beat: int) -> bool:
        return self.start <= beat < self.end

    def encloses(self, other: BeatRange) -> bool:
        return self.start <= other.start and other.end <= self.end


def validate_source_range(span: BeatRange, beat_count: int) -> BeatRange:
    if span.end > beat_count:
        raise SourceRangeError('源区间超过录音末拍')
    return span


def coalesce(spans: Iterable[BeatRange]) -> tuple[BeatRange, ...]:
    merged: list[BeatRange] = []
    for span in sorted(spans):
        if merged and span.start <= merged[-1].end:
            previous = merged.pop()
            merged.append(BeatRange(previous.start, max(previous.end, span.end)))
        else:
            merged.append(span)
    return tuple(merged)
