from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
import wave
from contextlib import closing, contextmanager
from dataclasses import dataclass
from html.parser import HTMLParser
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from web.server import connect_workspace, create_server


@dataclass(frozen=True)
class Reply:
    status: int
    headers: dict[str, str]
    body: bytes

    @property
    def text(self) -> str:
        return self.body.decode('utf-8')


@dataclass(frozen=True)
class Form:
    route: str
    fields: dict[str, str]


class FormReader(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.forms: dict[str, Form] = {}
        self.current: Form | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == 'form' and 'id' in values:
            self.current = Form(values['action'], {})
            self.forms[values['id']] = self.current
        elif tag == 'input' and self.current and 'name' in values:
            self.current.fields[values['name']] = values.get('value', '')

    def handle_endtag(self, tag: str) -> None:
        if tag == 'form':
            self.current = None


def read_form(reply: Reply, name: str) -> Form:
    reader = FormReader()
    reader.feed(reply.text)
    return reader.forms[name]


@dataclass(frozen=True)
class Browser:
    port: int

    def request(self, route: str, fields: dict | None = None) -> Reply:
        with closing(HTTPConnection('127.0.0.1', self.port, timeout=5)) as client:
            if fields is None:
                client.request('GET', route)
            else:
                body = urlencode(fields).encode('ascii')
                client.request('POST', route, body, {'Content-Type': 'application/x-www-form-urlencoded'})
            response = client.getresponse()
            return Reply(response.status, dict(response.getheaders()), response.read())

    def submit(self, form: Form, **changes: object) -> Reply:
        return self.request(form.route, {**form.fields, **changes})

    def data(self, route: str) -> dict:
        reply = self.request(route)
        if reply.status != 200:
            raise AssertionError((route, reply.status, reply.text))
        return json.loads(reply.body)


@contextmanager
def running_workspace(path: Path):
    with create_server(path, quiet=True) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()
        try:
            yield Browser(server.server_port)
        finally:
            server.shutdown()
            thread.join()


def sample() -> dict:
    file = Path(__file__).resolve().parents[1] / 'examples' / 'walk.json'
    return json.loads(file.read_text(encoding='utf-8'))


def intake(browser: Browser, **changes: object) -> Reply:
    data = sample()
    data['beats'] = '\n'.join(data['beats'])
    data['excerpts'] = '\n'.join(f"{item['start']}:{item['end']}:{item['name']}" for item in data['excerpts'])
    return browser.submit(read_form(browser.request('/'), 'intake'), **(data | changes))


def redirect(reply: Reply) -> str:
    if reply.status != 303:
        raise AssertionError(f'预期跳转，实际 {reply.status} {reply.text}')
    return reply.headers['Location']


def make_draft(browser: Browser, start: int = 0, end: int = 8, target: int = 0) -> str:
    form = read_form(browser.request('/'), 'create')
    response = browser.submit(form, title='桥头访谈', recording_id='O', source_start=start,
                              source_end=end, target_start=target)
    return redirect(response)


def root(url: str) -> str:
    return urlsplit(url).path


def draft_id(url: str) -> int:
    return int(root(url).rsplit('/', 1)[1])


def subroute(url: str, suffix: str) -> str:
    parts = urlsplit(url)
    query = f'?{parts.query}' if parts.query else ''
    return f'{parts.path}/{suffix}{query}'


def preview(browser: Browser, url: str) -> dict:
    return browser.data(subroute(url, 'preview.json'))


def audio(browser: Browser, url: str) -> bytes:
    reply = browser.request(subroute(url, 'audio.wav'))
    if reply.status != 200 or reply.headers['Content-Type'] != 'audio/wav':
        raise AssertionError((url, reply.status, reply.headers))
    return reply.body


def wave_beats(payload: bytes) -> list[bytes]:
    with wave.open(io.BytesIO(payload), 'rb') as stream:
        params = (stream.getnchannels(), stream.getsampwidth(), stream.getframerate())
        if params != (1, 2, 8000) or stream.getnframes() % 1600:
            raise AssertionError((params, stream.getnframes()))
        return [stream.readframes(1600) for _ in range(stream.getnframes() // 1600)]


def sounding(payload: bytes) -> list[int]:
    return [index for index, beat in enumerate(wave_beats(payload)) if any(beat)]


def ranges(data: dict, state: str) -> list[list[int]]:
    return [[span['start'], span['end']] for span in data['spans'] if span['state'] == state]


def edit(browser: Browser, url: str, verb: str, clip_id: str, at: int | str = '') -> str:
    form = read_form(browser.request(url), 'edit')
    return redirect(browser.submit(form, verb=verb, clip_id=clip_id, at=at))


def clip_starting(data: dict, position: int) -> str:
    return next(clip['clip_id'] for clip in data['clips'] if clip['target']['start'] == position)


def split_move_copy(browser: Browser, initial: str) -> str:
    split = edit(browser, initial, 'split', clip_starting(preview(browser, initial), 0), 4)
    right = clip_starting(preview(browser, split), 4)
    moved = edit(browser, split, 'move', right, 8)
    return edit(browser, moved, 'copy', right, 4)


def split_out_moved_beat_five(browser: Browser, filled: str) -> str:
    cut = edit(browser, filled, 'split', clip_starting(preview(browser, filled), 8), 9)
    cut = edit(browser, cut, 'split', clip_starting(preview(browser, cut), 9), 10)
    return edit(browser, cut, 'delete', clip_starting(preview(browser, cut), 9))


def freeze(browser: Browser, url: str) -> str:
    page = browser.request(url)
    reviewed = redirect(browser.submit(read_form(page, 'review')))
    return redirect(browser.submit(read_form(browser.request(reviewed), 'freeze')))


def scenario(case_id: str, input_data: dict, expected: object, actual: object,
             downstream_expected: object, downstream_actual: object, code_paths: list[str], oracle: str) -> None:
    item = {'case_id': case_id, 'input': input_data, 'expected': expected, 'actual': actual,
            'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
            'code_paths': code_paths, 'oracle': oracle}
    print('POINTWISE_SCENARIO ' + json.dumps(item, ensure_ascii=False, separators=(',', ':')), flush=True)


class WorkspaceTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(self.directory) / 'workspace.sqlite3'
        self.browser = self.enterContext(running_workspace(self.path))
        self.assertEqual(intake(self.browser).status, 200)

    def db(self):
        return closing(connect_workspace(self.path))
