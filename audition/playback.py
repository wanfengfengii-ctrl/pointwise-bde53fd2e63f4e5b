import hashlib
import io
import struct
import wave

from audition.sequence import AuditionSequence

SAMPLE_RATE = 8000
BEAT_SAMPLES = 1600


def _signal(value: str) -> bytes:
    digest = hashlib.sha256(value.encode('utf-8')).digest()
    period = 12 + int.from_bytes(digest[:2], 'big') % 37
    positive = struct.pack('<h', 9000)
    negative = struct.pack('<h', -9000)
    cycle = positive * (period // 2) + negative * (period - period // 2)
    cycles = (BEAT_SAMPLES + period - 1) // period
    return (cycle * cycles)[:BEAT_SAMPLES * 2]


def render_wave(sequence: AuditionSequence) -> bytes:
    buffer = io.BytesIO()
    quiet = bytes(BEAT_SAMPLES * 2)
    signals: dict[str, bytes] = {}
    with wave.open(buffer, 'wb') as out:
        out.setparams((1, 2, SAMPLE_RATE, len(sequence.beats) * BEAT_SAMPLES, 'NONE', 'not compressed'))
        for beat in sequence.beats:
            if beat.state == 'audible':
                value = beat.value
                if value not in signals:
                    signals[value] = _signal(value)
                out.writeframesraw(signals[value])
            else:
                out.writeframesraw(quiet)
    return buffer.getvalue()
