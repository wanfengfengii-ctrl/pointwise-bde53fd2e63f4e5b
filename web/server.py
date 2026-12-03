import argparse
import re
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from edit.store import initialize_edit_schema
from crossfade.store import initialize_crossfade_schema
from publish.store import initialize_publish_schema
from sources.store import initialize_source_schema
from web.crossfade import (
    handle_crossfade_action,
    handle_crossfade_create,
    handle_crossfade_page,
    handle_crossfade_audio,
    handle_crossfade_manifest,
    handle_crossfade_state,
    handle_window_audio,
)
from web.edit_forms import form_integer
from web.workspace import (
    Response, _status, error_page, handle_create, handle_edit, handle_freeze,
    handle_intake, handle_mute, handle_playback, handle_preview_data, handle_receipt,
    handle_recording, handle_review, render_home, render_workspace,
)

DRAFT_ROUTE = re.compile(r'/drafts/([0-9]+)(?:/([a-z.]+))?')
RECEIPT_ROUTE = re.compile(r'/receipts/([A-Za-z0-9]+)(?:/(audio\.wav|manifest\.json))?')
CROSSFADE_ROUTE = re.compile(r'/crossfades/([A-Za-z0-9]+)(?:/([A-Za-z0-9.]+))?')


def connect_workspace(path: str | Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=5, isolation_level=None)
    db.execute('PRAGMA foreign_keys = ON')
    return db


def initialize_workspace(path: str | Path) -> None:
    with closing(connect_workspace(path)) as db:
        initialize_source_schema(db)
        initialize_edit_schema(db)
        initialize_publish_schema(db)
        initialize_crossfade_schema(db)


def _fields(encoded: str) -> dict[str, str]:
    parsed = parse_qs(encoded, keep_blank_values=True, encoding='utf-8', errors='strict', max_num_fields=32)
    if any(len(values) != 1 for values in parsed.values()):
        raise ValueError('同一表单字段只应提交一次')
    return {key: values[0] for key, values in parsed.items()}


def _dispatch_get(db: sqlite3.Connection, path: str, query: dict[str, str]) -> Response:
    if path == '/':
        return render_home(db)
    if path == '/recordings':
        return handle_recording(db, query.get('recording_id', ''))
    if path == '/receipts':
        return handle_receipt(db, query.get('receipt', ''))
    receipt = RECEIPT_ROUTE.fullmatch(path)
    if receipt:
        return handle_receipt(db, receipt[1], receipt[2] or '')
    crossfade = CROSSFADE_ROUTE.fullmatch(path)
    if crossfade:
        proof_id, part = crossfade[1], crossfade[2] or ''
        if part == 'state.json':
            return handle_crossfade_state(db, proof_id)
        if part == 'audio.wav':
            return handle_crossfade_audio(db, proof_id, query.get('view', ''))
        if part == 'window.wav':
            return handle_window_audio(
                db, proof_id, query.get('window', ''), query.get('heard', ''))
        if part == 'manifest.json':
            return handle_crossfade_manifest(db, proof_id, query.get('view', ''))
        if part == '':
            return handle_crossfade_page(db, proof_id)
    draft = DRAFT_ROUTE.fullmatch(path)
    if draft:
        draft_id = form_integer(draft[1], '稿号', identifier=True)
        rev = form_integer(query['rev'], '修订号', identifier=True) if 'rev' in query else None
        handlers = {None: render_workspace, 'audio.wav': handle_playback, 'preview.json': handle_preview_data}
        if draft[2] in handlers:
            return handlers[draft[2]](db, draft_id, rev)
    return error_page('无此入口', 404)


def _dispatch_post(db: sqlite3.Connection, path: str, fields: dict[str, str]) -> Response:
    if path == '/recordings':
        return handle_intake(db, fields)
    if path == '/drafts':
        return handle_create(db, fields)
    draft = DRAFT_ROUTE.fullmatch(path)
    handlers = {'edit': handle_edit, 'mute': handle_mute, 'review': handle_review,
                'freeze': handle_freeze, 'crossfades': handle_crossfade_create}
    if draft and draft[2] in handlers:
        draft_id = form_integer(draft[1], '稿号', identifier=True)
        return handlers[draft[2]](db, draft_id, fields)
    crossfade = CROSSFADE_ROUTE.fullmatch(path)
    if crossfade and crossfade[2] in ('overlap', 'confirm', 'freeze'):
        return handle_crossfade_action(db, crossfade[1], crossfade[2], fields)
    return error_page('无此入口', 404)


def create_server(
    path: str | Path, port: int = 0, *, quiet: bool = False
) -> ThreadingHTTPServer:
    initialize_workspace(path)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            if not quiet:
                super().log_message(fmt, *args)

        def _form(self) -> dict[str, str]:
            if self.headers.get_content_type() != 'application/x-www-form-urlencoded':
                raise ValueError('请提交网页表单')
            length = form_integer(self.headers.get('Content-Length', ''), '表单长度')
            if length > 1_048_576:
                raise ValueError('表单过大')
            body = self.rfile.read(length)
            if len(body) != length:
                raise ValueError('表单未完整送达')
            return _fields(body.decode('utf-8'))

        def _respond(self, response: Response) -> None:
            self.send_response(response.status)
            self.send_header('Content-Type', response.content_type)
            self.send_header('Content-Length', str(len(response.body)))
            self.send_header('Cache-Control', 'no-store')
            for name, value in response.headers:
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(response.body)

        def _serve(self, post: bool) -> None:
            try:
                target = urlsplit(self.path)
                fields = self._form() if post else _fields(target.query)
                dispatch = _dispatch_post if post else _dispatch_get
                with closing(connect_workspace(path)) as db:
                    response = dispatch(db, target.path, fields)
            except (LookupError, ValueError) as error:
                response = error_page(str(error), _status(error))
            except sqlite3.Error:
                response = error_page('工作库暂时无法办理，请重试', 503)
            self._respond(response)

        def do_GET(self) -> None:
            self._serve(False)

        def do_POST(self) -> None:
            self._serve(True)

    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


def main() -> None:
    parser = argparse.ArgumentParser(description='桂桥口述史试听剪辑台')
    parser.add_argument('--db', type=Path, default=Path('var/workspace.sqlite3'))
    parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
    args.db.parent.mkdir(parents=True, exist_ok=True)
    with create_server(args.db, args.port) as server:
        print(f'http://127.0.0.1:{server.server_port}/', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
