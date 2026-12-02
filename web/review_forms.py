from dataclasses import dataclass
from html import escape

from web.edit_forms import InvalidEditForm, form_integer


class InvalidSelectionForm(ValueError):
    pass


@dataclass(frozen=True)
class PageSelection:
    draft_id: int
    revision: int
    start: int
    end: int


def render_mute_form(draft_id: int, revision: int, selection: PageSelection | None = None) -> str:
    start = '' if selection is None else str(selection.start)
    end = '' if selection is None else str(selection.end)
    return f'''<form id="mute" method="post" action="/drafts/{draft_id}/mute">
      <input type="hidden" name="viewed_revision" value="{revision}">
      <label>起拍 <input name="start" type="number" min="0" value="{start}" required></label>
      <label>止拍（不含） <input name="end" type="number" min="1" value="{end}" required></label>
      <button>静音圈选</button>
    </form>'''


def parse_mute_form(draft_id: int, fields: dict[str, str]) -> PageSelection:
    try:
        revision = form_integer(fields.get('viewed_revision', ''), '所见修订号', identifier=True)
        start = form_integer(fields.get('start', ''), '起拍')
        end = form_integer(fields.get('end', ''), '止拍')
    except InvalidEditForm as error:
        raise InvalidSelectionForm(str(error)) from error
    return PageSelection(draft_id, revision, start, end)


def render_selection_error(selection: PageSelection, message: str) -> str:
    revision = selection.revision
    return (f'<p class="error" role="alert" data-viewed-revision="{revision}">'
            f'{escape(message)}。原圈选 r{revision} [{selection.start}, {selection.end})。</p>')
