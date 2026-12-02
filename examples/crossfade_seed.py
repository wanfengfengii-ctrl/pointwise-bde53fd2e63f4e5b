"""Prepare and verify a three-clip ordinary audition via the existing web forms."""

import io
import tempfile
import wave
from pathlib import Path

from tests.support import (
    audio, clip_starting, edit, freeze, intake, preview, read_form, redirect,
    running_workspace, subroute,
)


def prepare(browser, recording_id="O", beats=("A", "B", "C")):
    reply = intake(browser, recording_id=recording_id, beats="\n".join(beats),
                   reference="叠化校样夹具", excerpts="0:1:开头\n1:2:中段\n2:3:收尾")
    assert reply.status == 200 and f"录音 {recording_id} 已登记，共 3 拍" in reply.text
    create = read_form(browser.request("/"), "create")
    url = redirect(browser.submit(create, title=f"三片试听 {recording_id}", recording_id=recording_id,
                                  source_start=0, source_end=3, target_start=0))
    for at in (1, 2):
        active = clip_starting(preview(browser, url), at - 1)
        url = edit(browser, url, "split", active, at)
    page = preview(browser, url)
    expected_targets = [{"start": 0, "end": 1}, {"start": 1, "end": 2}, {"start": 2, "end": 3}]
    assert [clip["target"] for clip in page["clips"]] == expected_targets
    assert [beat["value"] for beat in page["beats"]] == list(beats)
    assert [beat["state"] for beat in page["beats"]] == ["audible"] * 3
    return url


def verify(browser):
    url = prepare(browser)
    payload = audio(browser, url)
    receipt = freeze(browser, url)
    manifest = browser.data(subroute(receipt, "manifest.json"))
    with wave.open(io.BytesIO(payload), "rb") as stream:
        params = (stream.getnchannels(), stream.getsampwidth(), stream.getframerate(), stream.getnframes())
    assert params == (1, 2, 8000, 4800), params
    assert audio(browser, receipt) == payload
    expected = [("O", 0), ("O", 1), ("O", 2)]
    actual = [(cue["recording_id"], cue["source_beat"]) for cue in manifest["cues"]]
    assert actual == expected, actual
    print(f"普通三片试听 {url} → {receipt}，{params[3]} 帧，逐拍出处 {actual}")


def main():
    with tempfile.TemporaryDirectory() as directory:
        with running_workspace(Path(directory) / "crossfade-seed.sqlite3") as browser:
            verify(browser)


if __name__ == "__main__":
    main()
