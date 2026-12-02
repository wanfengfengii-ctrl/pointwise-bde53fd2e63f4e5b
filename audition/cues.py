import sqlite3
from dataclasses import dataclass

from audition.sequence import AuditionSequence
from sources.catalog import require_recording
from sources.credits import source_credit_at
from sources.store import Recording


@dataclass(frozen=True)
class ProvenanceCue:
    target_beat: int
    recording_id: str
    source_beat: int
    state: str
    speaker: str
    archive: str
    reference: str
    excerpts: tuple[str, ...]


def build_cues(db: sqlite3.Connection, sequence: AuditionSequence) -> tuple[ProvenanceCue, ...]:
    recordings: dict[str, Recording] = {}
    cues = []
    for beat in sequence.beats:
        if beat.recording_id is None:
            continue
        if beat.recording_id not in recordings:
            recordings[beat.recording_id] = require_recording(db, beat.recording_id)
        recording = recordings[beat.recording_id]
        credit, names = source_credit_at(recording.credit, recording.excerpts, beat.source_beat)
        cues.append(ProvenanceCue(beat.target_beat, beat.recording_id, beat.source_beat, beat.state,
                                  credit.speaker, credit.archive, credit.reference, names))
    return tuple(cues)
