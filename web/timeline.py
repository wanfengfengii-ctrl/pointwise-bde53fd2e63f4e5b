from html import escape

from audition.coverage import TrackCoverage
from audition.cues import ProvenanceCue
from audition.sequence import AuditionSequence
from edit.store import DraftRevision

STATE_LABELS = {'gap': '缺拍', 'audible': '有声', 'muted': '静音'}


def render_timeline(
    revision: DraftRevision,
    sequence: AuditionSequence,
    coverage: TrackCoverage,
    cues: tuple[ProvenanceCue, ...],
) -> str:
    spans = ''.join(f'<li>[{span.start}, {span.end}) {STATE_LABELS[span.state]}</li>'
                    for span in coverage.spans)
    if not spans:
        spans = '<li>空轨</li>'
    cue_at = {cue.target_beat: cue for cue in cues}
    rows = []
    for beat in sequence.beats:
        cue = cue_at.get(beat.target_beat)
        if cue is None:
            value = '—'
            source = '—'
        else:
            value = escape(beat.value)
            details = ' · '.join((f'{cue.recording_id} 原拍 {cue.source_beat}', cue.speaker,
                                  cue.archive, cue.reference, *cue.excerpts))
            source = escape(details)
        rows.append(f'<tr data-beat="{beat.target_beat}" data-state="{beat.state}">'
                    f'<th scope="row">{beat.target_beat}</th><td>{STATE_LABELS[beat.state]}</td>'
                    f'<td>{value}</td><td>{source}</td></tr>')
    clips = ''.join(f'<li>{escape(clip.clip_id)} · [{clip.target.start}, {clip.target.end}) · '
                    f'{escape(clip.recording_id)} [{clip.source.start}, {clip.source.end})</li>'
                    for clip in revision.clips)
    return (f'<section aria-label="时间轴"><h2>时间轴</h2><p>{coverage.length} 拍，'
            f'占位 {coverage.occupied} 拍</p><ul>{spans}</ul>'
            f'<h3>片段</h3><ul>{clips or "<li>无片段</li>"}</ul>'
            f'<table><thead><tr><th>目标拍</th><th>状态</th><th>拍值</th><th>录音出处</th>'
            f'</tr></thead><tbody>{"".join(rows)}</tbody></table></section>')
