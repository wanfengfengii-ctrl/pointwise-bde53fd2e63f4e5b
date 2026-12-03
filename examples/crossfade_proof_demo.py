"""桂桥叠化校样端到端演示：三片夹具的三条剧本。

用法：python3 -B -m examples.crossfade_proof_demo
在临时库中启动真实网页服务，走登记 → 三片剪开 → 开办叠化校样 →
整轨/两窗播放与逐帧复算 → 逐窗确认 → 冲突保护 → 签发领取号 → 重开复领。
"""

from __future__ import annotations

import io
import json
import tempfile
import wave
from fractions import Fraction
from pathlib import Path

from examples.crossfade_seed import prepare
from tests.support import (
    Browser, read_form, redirect, running_workspace,
)


def _json(browser: Browser, route: str) -> dict:
    reply = browser.request(route)
    assert reply.status == 200, (route, reply.status, reply.text[:400])
    return json.loads(reply.body)


def _samples(payload: bytes) -> list[int]:
    with wave.open(io.BytesIO(payload), 'rb') as stream:
        assert (stream.getnchannels(), stream.getsampwidth(), stream.getframerate()) == (1, 2, 8000)
        return list(__import__('struct').unpack(f'<{stream.getnframes()}h', stream.readframes(stream.getnframes())))


def _create(browser: Browser, draft_url: str, w1: int, w2: int) -> str:
    form = read_form(browser.request(draft_url), 'crossfade-create')
    return redirect(browser.submit(form, overlap1=str(w1), overlap2=str(w2)))


def _confirm(browser: Browser, proof: str, window: int, heard: str) -> int:
    return browser.request(f'{proof}/confirm', {'window': str(window), 'heard': heard}).status


def scenario_one(browser: Browser) -> None:
    draft = prepare(browser)
    proof = _create(browser, draft, 1200, 1200)
    state = _json(browser, f'{proof}/state.json')
    assert state['length_frames'] == 2400
    assert [(w['start'], w['end']) for w in state['windows']] == [(400, 1600), (800, 2000)]
    full = _samples(browser.request(f'{proof}/audio.wav?view=V1').body)
    heard = {w['window']: w['heard'] for w in state['windows']}
    w1 = _samples(browser.request(f'{proof}/window.wav?window=1&heard={heard[1]}').body)
    w2 = _samples(browser.request(f'{proof}/window.wav?window=2&heard={heard[2]}').body)
    assert w1 == full[400:1600] and w2 == full[800:2000]
    manifest = _json(browser, f'{proof}/manifest.json?view=V1')
    assert [(c['source_frame']) for c in manifest['frames'][1000]] == [1000, 2200, 3400]
    assert all(sum((Fraction(c['weight']) for c in f), Fraction(0)) == 1 for f in manifest['frames'] if f)
    assert _confirm(browser, proof, 1, heard[1]) == 303
    assert browser.request(f'{proof}/freeze', {'view': 'V1'}).status == 409  # 只确认首窗
    assert _confirm(browser, proof, 2, heard[2]) == 303
    issued = redirect(browser.request(f'{proof}/freeze', {'view': 'V1'}))
    receipt_manifest = browser.data(f'{issued}/manifest.json')
    assert browser.request(f'{issued}/audio.wav').body == browser.request(
        f'{proof}/audio.wav?view=V1').body
    print(f'[剧本1] {proof} 两窗 1200/1200 → 整轨 2400 帧；第1000帧三贡献 '
          f'{[c["source_frame"] for c in manifest["frames"][1000]]}；'
          f'两窗切片与整轨一致；双确认后签发 {issued}，'
          f'确认 {len(receipt_manifest["confirmations"])} 条，WAV 同字节。')


def scenario_two(browser: Browser) -> None:
    draft = prepare(browser)  # 同一素材再建一份稿（新稿号），演示另开校样
    proof = _create(browser, draft, 1200, 400)
    state = _json(browser, f'{proof}/state.json')
    h1 = state['windows'][0]['heard']
    h2_old = state['windows'][1]['heard']
    assert _confirm(browser, proof, 1, h1) == 303
    ok = browser.request(f'{proof}/overlap', {'view': 'V1', 'window': '2', 'frames': '200'})
    assert ok.status == 303, ok.text
    state2 = _json(browser, f'{proof}/state.json')
    assert state2['view'] == 'V2'
    assert [(w['start'], w['end'], w['confirmed']) for w in state2['windows']] == [
        (400, 1600, True), (1800, 2000, False)]
    assert _confirm(browser, proof, 2, h2_old) == 409  # 旧听样失效
    denied = browser.request(f'{proof}/overlap', {'view': 'V2', 'window': '2', 'frames': '1200'})
    assert denied.status == 409 and '整笔修改拒绝' in denied.text
    state3 = _json(browser, f'{proof}/state.json')
    assert state3['view'] == 'V2' and state3['windows'][0]['confirmed']
    print(f'[剧本2] {proof} 首窗1200/次窗400，确认首窗；次窗 400→200 受理（首窗三项不变）；'
          f'旧次窗听样确认 409；次窗→1200 因首窗共享贡献变化返回 409，原校样与确认保留。')


def scenario_three(browser: Browser) -> None:
    draft = prepare(browser, recording_id='O9', beats=('9', '9', '9'))
    proof = _create(browser, draft, 1200, 400)
    state = _json(browser, f'{proof}/state.json')
    assert _confirm(browser, proof, 1, state['windows'][0]['heard']) == 303
    denied = browser.request(f'{proof}/overlap', {'view': 'V1', 'window': '2', 'frames': '1200'})
    assert denied.status == 409 and '逐帧贡献' in denied.text
    print(f'[剧本3] 三拍值均为 9（周期25整除位移）：次窗扩到1200后首窗声音碰巧相同，'
          f'但末片在首窗 [800,1600) 新增贡献，{proof} 的修改仍被 409 拒绝。')


def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        with running_workspace(Path(directory) / 'crossfade-demo.sqlite3') as browser:
            scenario_one(browser)
            scenario_two(browser)
            scenario_three(browser)
    print('叠化校样三条剧本全部通过。')


if __name__ == '__main__':
    main()
