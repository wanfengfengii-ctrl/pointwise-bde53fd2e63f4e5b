from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass
from html import escape

from audition.coverage import summarize_coverage
from audition.cues import build_cues
from audition.playback import render_wave
from audition.sequence import build_sequence
from edit.drafts import create_draft
from edit.mutes import IncompleteSelection, apply_mute
from edit.placement import DestinationOccupied
from edit.revisions import DraftNotFound, RevisionNotFound, StaleEdit, apply_edit, get_revision
from edit.store import list_drafts
from publish.freeze import EmptyTrack, freeze_revision
from publish.receipts import ReceiptNotFound, read_frozen_sample
from publish.review import UnreviewedRevision, confirm_review
from publish.store import load_review
from sources.catalog import RecordingNotFound, require_recording
from sources.credits import NamedExcerpt, SourceCredit
from sources.intake import RecordingConflict, register_recording
from sources.ranges import BeatRange
from sources.store import list_recordings
from web.edit_forms import form_integer, parse_create_form, parse_edit_form, render_create_form, render_edit_form
from web.review_forms import PageSelection, parse_mute_form, render_mute_form, render_selection_error
from web.timeline import render_timeline


@dataclass(frozen=True)
class Response:
    status: int
    content_type: str
    body: bytes = b''
    headers: tuple[tuple[str, str], ...] = ()


def page(title: str, content: str, status: int = 200) -> Response:
    html = f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
      <meta name="viewport" content="width=device-width, initial-scale=1">
      <title>{escape(title)}</title><style>
      body {{ font: 1rem/1.6 system-ui, sans-serif; background: #f8f6f0; color: #182620;
              max-width: 62rem; padding: 1rem; margin: auto; }}
      main {{ background: white; padding: clamp(1rem, 4vw, 2.5rem); }}
      a {{ color: #125641; }}
      form {{ display: flex; flex-wrap: wrap; gap: .8rem; align-items: end; margin: .8rem 0; }}
      label {{ display: grid; gap: .2rem; }}
      input, textarea, select, button {{ font: inherit; padding: .3rem; }}
      input[type=number] {{ width: 7ch; }}
      button {{ background: #125641; color: white; border: 0; padding: .45rem .85rem; cursor: pointer; }}
      table {{ border-collapse: collapse; width: 100%; }}
      td, th {{ text-align: left; border-bottom: 1px solid #d8e0d8; padding: .25rem .45rem; }}
      .error {{ color: #9d281d; }}
      [data-state=muted] {{ background: #eef0e8; }}
      [data-state=gap] {{ color: #555; }}
      audio {{ max-width: 100%; }}
      </style><body><nav><a href="/">桂桥试听剪辑台</a></nav>
      <main><h1>{escape(title)}</h1>{content}</main></body></html>'''
    return Response(status, 'text/html; charset=utf-8', html.encode('utf-8'))


def error_page(message: str, status: int) -> Response:
    return page('办理结果', f'<p class="error" role="alert">{escape(message)}</p>', status)


def _data(value: object) -> Response:
    payload = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return Response(200, 'application/json; charset=utf-8', payload)


def _redirect(path: str) -> Response:
    return Response(303, 'text/plain; charset=utf-8', headers=(('Location', path),))


def _draft_url(draft_id: int, revision: int) -> str:
    return f'/drafts/{draft_id}?rev={revision}'


def _revision_field(fields: dict[str, str]) -> int:
    return form_integer(fields.get('revision', ''), '正式修订号', identifier=True)


def _status(error: Exception) -> int:
    from crossfade.service import CrossfadeConflict, CrossfadeNotFound, HearingUnavailable
    if isinstance(error, (DraftNotFound, RevisionNotFound, ReceiptNotFound, RecordingNotFound,
                          CrossfadeNotFound)):
        return 404
    if isinstance(error, (RecordingConflict, StaleEdit, DestinationOccupied, IncompleteSelection,
                          UnreviewedRevision, EmptyTrack, CrossfadeConflict, HearingUnavailable)):
        return 409
    return 400


def _intake_form(fields: dict[str, str]) -> str:
    recording = escape(fields.get('recording_id', ''))
    speaker = escape(fields.get('speaker', ''))
    archive = escape(fields.get('archive', ''))
    reference = escape(fields.get('reference', ''))
    beats = escape(fields.get('beats', ''))
    excerpts = escape(fields.get('excerpts', ''))
    return f'''<form id="intake" method="post" action="/recordings">
      <label>录音号 <input name="recording_id" value="{recording}" required></label>
      <label>讲述者 <input name="speaker" value="{speaker}" required></label>
      <label>保管处 <input name="archive" value="{archive}" required></label>
      <label>出处编号 <input name="reference" value="{reference}" required></label>
      <label>拍值（每行一拍） <textarea name="beats" required>{beats}</textarea></label>
      <label>具名录段（每行 起拍:止拍:名称） <textarea name="excerpts">{excerpts}</textarea></label>
      <button>登记录音</button>
    </form>'''


def render_home(
    db: sqlite3.Connection,
    *,
    intake_fields: dict[str, str] | None = None,
    create_fields: dict[str, str] | None = None,
    message: str = '',
    status: int = 200,
) -> Response:
    recordings = list_recordings(db)
    sources = []
    for recording in recordings:
        named = '；'.join(f'{item.name} [{item.span.start}, {item.span.end})' for item in recording.excerpts)
        detail = f'{recording.recording_id} · {len(recording.beats)} 拍 · {recording.credit.speaker}'
        sources.append(f'<li>{escape(detail)} {escape(named)}</li>')
    drafts = ''.join(f'<li><a href="/drafts/{draft_id}">{escape(title)}</a> · r{head}</li>'
                     for draft_id, title, head in list_drafts(db))
    role = 'alert' if status >= 400 else 'status'
    notice = f'<p role="{role}">{escape(message)}</p>' if message else ''
    create = render_create_form(recordings, create_fields or {}) if recordings else '<p>先登记一份录音。</p>'
    return page('口述史试听工作台', f'''{notice}
        <h2>录音与具名录段</h2><ul>{''.join(sources) or '<li>暂无录音</li>'}</ul>
        {_intake_form(intake_fields or {})}
        <h2>建立试听稿</h2>{create}
        <h2>继续剪辑</h2><ul>{drafts or '<li>暂无稿件</li>'}</ul>
        <h2>领取固定试听件</h2>
        <form id="pickup" method="get" action="/receipts">
          <label>领取号 <input name="receipt" placeholder="F000001" required></label><button>领取</button>
        </form>''', status)


def _intake_excerpts(text: str) -> tuple[NamedExcerpt, ...]:
    excerpts = []
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = line.split(':', 2)
        if len(parts) != 3:
            raise ValueError('具名录段须使用 起拍:止拍:名称')
        start, end, name = parts
        span = BeatRange(form_integer(start.strip(), '录段起拍'), form_integer(end.strip(), '录段止拍'))
        excerpts.append(NamedExcerpt(name.strip(), span))
    return tuple(excerpts)


def handle_intake(db: sqlite3.Connection, fields: dict[str, str]) -> Response:
    credit = SourceCredit(fields.get('speaker', ''), fields.get('archive', ''), fields.get('reference', ''))
    try:
        recording = register_recording(db, fields.get('recording_id', ''),
                                       fields.get('beats', '').splitlines(), credit,
                                       _intake_excerpts(fields.get('excerpts', '')))
    except ValueError as error:
        return render_home(db, intake_fields=fields, message=str(error), status=_status(error))
    return render_home(db, message=f'录音 {recording.recording_id} 已登记，共 {len(recording.beats)} 拍')


def handle_recording(db: sqlite3.Connection, recording_id: str) -> Response:
    return _data(asdict(require_recording(db, recording_id)))


def handle_create(db: sqlite3.Connection, fields: dict[str, str]) -> Response:
    try:
        draft = create_draft(db, *parse_create_form(fields))
    except (ValueError, RecordingNotFound) as error:
        return render_home(db, create_fields=fields, message=str(error), status=_status(error))
    return _redirect(_draft_url(draft.draft_id, draft.number))


def _review_controls(draft_id: int, revision: int, reviewed: bool) -> str:
    url = f'/drafts/{draft_id}'
    label = '已审核' if reviewed else '待审核'
    return f'''<section><h2>审核与冻结</h2><p>r{revision} {label}</p>
      <form id="review" method="post" action="{url}/review">
        <input type="hidden" name="revision" value="{revision}"><button>确认已试听本版</button>
      </form>
      <form id="freeze" method="post" action="{url}/freeze">
        <input type="hidden" name="revision" value="{revision}"><button>冻结本版</button>
      </form></section>'''


def render_workspace(
    db: sqlite3.Connection,
    draft_id: int,
    number: int | None = None,
    *,
    status: int = 200,
    message: str = '',
    selection: PageSelection | None = None,
    edit_fields: dict[str, str] | None = None,
    crossfade_fields: dict[str, str] | None = None,
) -> Response:
    revision = get_revision(db, draft_id, number)
    current = get_revision(db, draft_id) if number is not None else revision
    sequence = build_sequence(db, revision)
    timeline = render_timeline(revision, sequence, summarize_coverage(sequence), build_cues(db, sequence))
    reviewed = load_review(db, draft_id, revision.number) is not None
    root = f'/drafts/{draft_id}'
    if selection is not None:
        notice = render_selection_error(selection, message)
    elif message:
        notice = f'<p class="error" role="alert">{escape(message)}</p>'
    else:
        notice = ''
    number = revision.number
    from web.crossfade import render_draft_crossfade_section
    crossfade_section = render_draft_crossfade_section(
        db, draft_id, number, crossfade_fields)
    return page(revision.title, f'''{notice}
      <p id="preview" data-revision="{number}">所见修订 r{number} · 当前稿 r{current.number}
        · <a href="{root}">打开当前稿</a></p>
      <audio controls preload="none" src="{root}/audio.wav?rev={number}"></audio>
      <p><a href="{root}/preview.json?rev={number}">逐拍数据</a></p>{timeline}
      <section><h2>编辑片段</h2>{render_edit_form(revision, edit_fields)}</section>
      <section><h2>审听圈选</h2>{render_mute_form(draft_id, number, selection)}</section>
      {crossfade_section}
      {_review_controls(draft_id, number, reviewed)}''', status)


def handle_preview_data(db: sqlite3.Connection, draft_id: int, number: int | None) -> Response:
    revision = get_revision(db, draft_id, number)
    sequence = build_sequence(db, revision)
    coverage = summarize_coverage(sequence)
    return _data({'draft_id': draft_id, 'title': revision.title, 'revision': revision.number,
                  'length': coverage.length, 'occupied': coverage.occupied, 'spans': [asdict(s) for s in coverage.spans],
                  'clips': [asdict(clip) for clip in revision.clips],
                  'beats': [asdict(beat) for beat in sequence.beats],
                  'cues': [asdict(cue) for cue in build_cues(db, sequence)]})


def handle_playback(db: sqlite3.Connection, draft_id: int, number: int | None = None) -> Response:
    sequence = build_sequence(db, get_revision(db, draft_id, number))
    return Response(200, 'audio/wav', render_wave(sequence))


def handle_edit(db: sqlite3.Connection, draft_id: int, fields: dict[str, str]) -> Response:
    number = None
    try:
        number, action = parse_edit_form(fields)
        revision = apply_edit(db, draft_id, number, action)
    except ValueError as error:
        try:
            return render_workspace(db, draft_id, number, status=_status(error),
                                    message=str(error), edit_fields=fields)
        except RevisionNotFound:
            return error_page(str(error), _status(error))
    return _redirect(_draft_url(draft_id, revision.number))


def handle_mute(db: sqlite3.Connection, draft_id: int, fields: dict[str, str]) -> Response:
    selection = parse_mute_form(draft_id, fields)
    try:
        outcome = apply_mute(db, selection.draft_id, selection.revision, selection.start, selection.end)
    except ValueError as error:
        return render_workspace(db, draft_id, selection.revision, status=_status(error),
                                message=str(error), selection=selection)
    return _redirect(_draft_url(draft_id, outcome.revision.number))


def handle_review(db: sqlite3.Connection, draft_id: int, fields: dict[str, str]) -> Response:
    record = confirm_review(db, draft_id, _revision_field(fields))
    return _redirect(_draft_url(draft_id, record.revision))


def handle_freeze(db: sqlite3.Connection, draft_id: int, fields: dict[str, str]) -> Response:
    number = _revision_field(fields)
    try:
        sample = freeze_revision(db, draft_id, number)
    except (UnreviewedRevision, EmptyTrack) as error:
        return render_workspace(db, draft_id, number, status=_status(error), message=str(error))
    return _redirect(f'/receipts/{sample.receipt}')


def handle_receipt(db: sqlite3.Connection, receipt: str, part: str = '') -> Response:
    sample = read_frozen_sample(db, receipt)
    if part == 'audio.wav':
        return Response(200, 'audio/wav', sample.audio)
    if part == 'manifest.json':
        return _data(sample.manifest)
    url = f'/receipts/{sample.receipt}'
    confirmation_html = ''
    confirmations = sample.manifest.get('confirmations') if isinstance(sample.manifest, dict) else None
    if confirmations:
        rows = ''.join(
            f'<li>第 {item["window"]} 窗 · 帧位 [{item["start"]}, {item["end"]})'
            f' · 确认听样 <code>{escape(str(item["heard"]))}</code></li>'
            for item in confirmations)
        frame_count = len(sample.manifest.get('frames', ()))
        confirmation_html = (
            f'<section><h2>叠化校样确认与逐帧贡献</h2><ul>{rows}</ul>'
            f'<p>清单含 {frame_count} 个输出帧的逐帧贡献与精确权重，'
            f'凭原录帧与权重可按清单 rule 复算 PCM。</p></section>')
    return page('固定试听件', f'''<p id="receipt">领取号 {sample.receipt} · 稿 {sample.draft_id} · r{sample.revision}</p>
      <audio controls preload="none" src="{url}/audio.wav"></audio>
      <p><a href="{url}/audio.wav" download>下载试听</a> · <a href="{url}/manifest.json">领取出处清单</a></p>
      {confirmation_html}''')
