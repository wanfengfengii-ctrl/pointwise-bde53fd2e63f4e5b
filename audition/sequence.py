import sqlite3
from dataclasses import dataclass

from edit.store import DraftRevision
from sources.catalog import require_recording
from sources.store import Recording


@dataclass(frozen=True)
class SequenceBeat:
    target_beat: int
    state: str
    value: str | None = None
    recording_id: str | None = None
    source_beat: int | None = None


@dataclass(frozen=True)
class AuditionSequence:
    draft_id: int
    revision: int
    beats: tuple[SequenceBeat, ...]


def build_sequence(db: sqlite3.Connection, revision: DraftRevision) -> AuditionSequence:
    recordings: dict[str, Recording] = {}
    result: list[SequenceBeat] = []
    for clip in revision.clips:
        if clip.recording_id not in recordings:
            recordings[clip.recording_id] = require_recording(db, clip.recording_id)
        recording = recordings[clip.recording_id]
        for target in range(len(result), clip.target.start):
            result.append(SequenceBeat(target, 'gap'))
        for target in range(clip.target.start, clip.target.end):
            source = clip.source.start + target - clip.target.start
            muted = any(span.contains(source) for span in clip.muted)
            state = 'muted' if muted else 'audible'
            result.append(SequenceBeat(target, state, recording.beats[source],
                                       recording.recording_id, source))
    return AuditionSequence(revision.draft_id, revision.number, tuple(result))
