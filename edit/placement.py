from dataclasses import dataclass
from typing import Iterable

from sources.ranges import BeatRange


class DestinationOccupied(ValueError):
    pass


class PlacementOutOfBounds(ValueError):
    pass


@dataclass(frozen=True)
class ClipPlacement:
    clip_id: str
    recording_id: str
    source: BeatRange
    target: BeatRange
    muted: tuple[BeatRange, ...] = ()

    def __post_init__(self) -> None:
        if self.source.length != self.target.length:
            raise PlacementOutOfBounds('源区间和目标区间长度须相同')
        if any(not self.source.encloses(span) for span in self.muted):
            raise PlacementOutOfBounds('静音范围须位于所在片段内')

    def target_to_source(self, span: BeatRange) -> BeatRange:
        return span.translated(self.source.start - self.target.start)

    def source_to_target(self, span: BeatRange) -> BeatRange:
        return span.translated(self.target.start - self.source.start)


def destination_at(start: int, length: int) -> BeatRange:
    if type(start) is not int or start < 0:
        raise PlacementOutOfBounds('目标起拍必须是非负整数')
    return BeatRange(start, start + length)


def slice_placement(clip: ClipPlacement, span: BeatRange, clip_id: str) -> ClipPlacement:
    if not clip.target.encloses(span):
        raise PlacementOutOfBounds('子片超出原片范围')
    source = clip.target_to_source(span)
    muted = tuple(part for item in clip.muted if (part := item.intersection(source)))
    return ClipPlacement(clip_id, clip.recording_id, source, span, muted)


def assert_clear_destination(
    clips: Iterable[ClipPlacement], target: BeatRange, *, excluding: str | None = None
) -> None:
    for clip in clips:
        if clip.clip_id != excluding and target.overlaps(clip.target):
            raise DestinationOccupied('目标占用')
