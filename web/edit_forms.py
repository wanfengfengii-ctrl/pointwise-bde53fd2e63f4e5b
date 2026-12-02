from html import escape

from edit.actions import EditAction
from edit.store import DraftRevision
from sources.ranges import BeatRange
from sources.store import Recording


class InvalidEditForm(ValueError):
    pass


def form_integer(raw: str, label: str, *, identifier: bool = False) -> int:
    if not raw.isascii() or not raw.isdecimal():
        raise InvalidEditForm(f'{label}须为非负整数')
    try:
        value = int(raw)
    except ValueError as error:
        raise InvalidEditForm(f'{label}超出整数范围') from error
    if identifier and not 1 <= value <= 2**63 - 1:
        raise InvalidEditForm(f'{label}超出编号范围')
    return value


def parse_create_form(fields: dict[str, str]) -> tuple[str, str, BeatRange, int]:
    start = form_integer(fields.get('source_start', ''), '源起拍')
    end = form_integer(fields.get('source_end', ''), '源止拍')
    target = form_integer(fields.get('target_start', ''), '目标起拍')
    return fields.get('title', ''), fields.get('recording_id', ''), BeatRange(start, end), target


def parse_edit_form(fields: dict[str, str]) -> tuple[int, EditAction]:
    revision = form_integer(fields.get('revision', ''), '正式修订号', identifier=True)
    action = fields.get('verb', '')
    if action not in ('split', 'move', 'copy', 'delete'):
        raise InvalidEditForm('请选择编辑动作')
    clip_id = fields.get('clip_id', '')
    if not clip_id:
        raise InvalidEditForm('请选择片段')
    at = None if action == 'delete' else form_integer(fields.get('at', ''), '切点或目标起拍')
    return revision, EditAction(action, clip_id, at)


def _option(value: str, label: str, selected: str) -> str:
    flag = ' selected' if value == selected else ''
    return f'<option value="{escape(value)}"{flag}>{escape(label)}</option>'


def render_create_form(recordings: tuple[Recording, ...], fields: dict[str, str]) -> str:
    options = ''.join(_option(item.recording_id, f'{item.recording_id} · {len(item.beats)} 拍',
                              fields.get('recording_id', '')) for item in recordings)
    title = escape(fields.get('title', ''))
    start = escape(fields.get('source_start', '0'))
    end = escape(fields.get('source_end', ''))
    target = escape(fields.get('target_start', '0'))
    return f'''<form id="create" method="post" action="/drafts">
      <label>稿名 <input name="title" value="{title}" required></label>
      <label>录音号 <select name="recording_id" required>{options}</select></label>
      <label>源起拍 <input name="source_start" type="number" min="0" value="{start}" required></label>
      <label>源止拍 <input name="source_end" type="number" min="1" value="{end}" required></label>
      <label>目标起拍 <input name="target_start" type="number" min="0" value="{target}" required></label>
      <button>建立试听稿</button>
    </form>'''


def render_edit_form(revision: DraftRevision, fields: dict[str, str] | None = None) -> str:
    if not revision.clips:
        return '<p>本版没有可编辑片段。</p>'
    values = fields or {}
    options = ''.join(
        _option(clip.clip_id, f'{clip.clip_id} · [{clip.target.start}, {clip.target.end})',
                values.get('clip_id', '')) for clip in revision.clips
    )
    verbs = ''.join(_option(value, label, values.get('verb', '')) for value, label in
                    (('split', '剪开'), ('move', '移动'), ('copy', '复制'), ('delete', '删除')))
    position = escape(values.get('at', ''))
    return f'''<form id="edit" method="post" action="/drafts/{revision.draft_id}/edit">
      <input type="hidden" name="revision" value="{revision.number}">
      <label>动作 <select name="verb">{verbs}</select></label>
      <label>片段 <select name="clip_id">{options}</select></label>
      <label>切点或目标起拍 <input name="at" type="number" min="0" value="{position}"></label>
      <button>提交编辑</button>
    </form>'''
