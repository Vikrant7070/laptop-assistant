"""Nova in VR (nova/core/vr.py, the /vr routes in nova/core/mobile.py, nova/core/app/vr_link.py)."""
import base64
import io
import threading
import time
import wave

import numpy as np
import pytest

from nova.core import app, mobile as mobile_mod, vr


@pytest.fixture
def m(tmp_path):
    f = mobile_mod._file()
    if f.exists():
        f.unlink()
    vrm = tmp_path / "model.vrm"
    vrm.write_bytes(b"glTF-fake")
    got = {"text": [], "heard": []}

    def on_message(text):
        got["text"].append(text)
        return {"reply": "Hi from the laptop"}

    mob = mobile_mod.Mobile(
        on_message=on_message, on_hear=lambda a: got["heard"].append(a) or "what time is it",
        on_speak=lambda t: (np.zeros(2400, np.float32), 24000),
        model=lambda: {"id": "nova", "name": "Nova", "path": vrm, "vrm": "/m/model.vrm?v=1", "fit": {}, "style": {}})
    mob.got = got
    mob.worker = threading.Thread(target=mob._run, daemon=True)
    mob.worker.start()
    yield mob
    mob.work.put(None)
    if f.exists():
        f.unlink()


def auth(m):
    m.new_pair_code()
    key, _ = m.pair(m.pair_code, "Meta Quest")
    return {"Authorization": "Bearer " + key}


def pcm(secs=1.0, rate=16000):
    s = (8000 * np.sin(np.arange(int(secs * rate)) / 5)).astype("<i2")
    return base64.b64encode(s.tobytes()).decode()


@pytest.mark.parametrize("method,path", [("get", "/m/model"), ("get", "/m/model.vrm"), ("post", "/m/hear"), ("post", "/m/speak")])
def test_vr_calls_need_a_device_key(m, method, path):
    c = m.app.test_client()
    r = c.post(path, json={"pcm": pcm(), "text": "hi"}) if method == "post" else c.get(path)
    assert r.status_code == 401


def test_the_page_is_served_without_a_key(m):
    r = m.app.test_client().get("/vr")
    assert r.status_code == 200 and b"immersive-ar" in r.data


def test_model_info_hides_the_file_path_and_the_file_comes_with_a_key(m):
    c, h = m.app.test_client(), auth(m)
    info = c.get("/m/model", headers=h).get_json()
    assert info["name"] == "Nova" and "path" not in info
    assert c.get("/m/model.vrm", headers=h).data == b"glTF-fake"


def test_push_to_talk_is_written_down_and_asked(m):
    c, h = m.app.test_client(), auth(m)
    r = c.post("/m/hear", json={"pcm": pcm(1.0, 48000), "rate": 48000}, headers=h)
    assert r.get_json() == {"text": "what time is it"}
    assert len(m.got["heard"][0]) == 16000                  # resampled to Whisper's 16 kHz
    end = time.time() + 3
    while not any(e["kind"] == "reply" for e in m.since(0)) and time.time() < end:
        time.sleep(0.02)
    assert m.got["text"] == ["what time is it"]


def test_bad_recordings_are_refused(m):
    c, h = m.app.test_client(), auth(m)
    assert c.post("/m/hear", json={"pcm": "%%%not base64", "rate": 16000}, headers=h).status_code == 400
    assert c.post("/m/hear", json={"pcm": pcm(), "rate": 5}, headers=h).status_code == 400


def test_speak_gives_a_wav_or_204_for_the_headsets_own_voice(m):
    c, h = m.app.test_client(), auth(m)
    r = c.post("/m/speak", json={"text": "Hello"}, headers=h)
    assert r.mimetype == "audio/wav"
    with wave.open(io.BytesIO(r.data)) as w:
        assert w.getframerate() == 24000 and w.getnframes() == 2400
    m.on_speak = lambda t: None
    assert c.post("/m/speak", json={"text": "Hello"}, headers=h).status_code == 204


def test_recordings_are_capped():
    assert len(vr.pcm_audio(pcm(vr.MAX_SECS + 5))) == vr.MAX_SECS * vr.RATE


# ---------------------------------------------------------------- the home-network listener

@pytest.mark.parametrize("addr,ok", [("192.168.1.20", True), ("10.0.0.5", True), ("127.0.0.1", True),
                                     ("::ffff:192.168.1.9", True), ("fe80::1%12", True), ("8.8.8.8", False),
                                     ("100.101.102.103", False), ("", False), ("nonsense", False)])
def test_only_the_home_network_is_answered(addr, ok):
    assert vr.home_network(addr) is ok


def test_outside_callers_get_403_before_the_app():
    seen = []
    wrapped = vr.HomeOnly(lambda env, sr: seen.append(1) or [b"app"])
    status = []
    out = wrapped({"REMOTE_ADDR": "52.1.2.3"}, lambda s, h: status.append(s))
    assert status == ["403 Forbidden"] and not seen and b"home network" in out[0]
    assert wrapped({"REMOTE_ADDR": "192.168.0.2"}, lambda s, h: None) == [b"app"]


def test_certificate_is_made_once_per_address():
    calls = []

    def fake_ps(script):
        calls.append(script)
        return base64.b64encode(b"cert").decode() + "\n" + base64.b64encode(b"key").decode() + "\n"

    for p in vr.cert_files():
        p.unlink(missing_ok=True)
    cert, key = vr.ensure_cert(["192.168.1.20"], fake_ps)
    assert "'192.168.1.20'" in calls[0]
    assert cert.read_text().startswith("-----BEGIN CERTIFICATE-----") and "PRIVATE KEY" in key.read_text()
    vr.ensure_cert(["192.168.1.20"], fake_ps)
    assert len(calls) == 1                                   # same address: the same certificate (no new warning)
    vr.ensure_cert(["192.168.1.21"], fake_ps)
    assert len(calls) == 2                                   # a new address: made again
    with pytest.raises(ValueError):
        vr.ensure_cert(["1.2.3.4'; Remove-Item x; '"], fake_ps)   # only real addresses reach PowerShell


def test_settings_switch_starts_and_stops_the_listener(monkeypatch):
    from nova.core.app import vr_link
    started = []
    monkeypatch.setattr(vr_link.vr_lan, "start", lambda: started.append(1) or True)
    monkeypatch.setattr(vr_link.vr_lan, "stop", lambda: started.append(0))
    monkeypatch.setattr(vr_link.vr_lan, "running", lambda: bool(started and started[-1]))
    monkeypatch.setattr(app.integrations.mobile, "start", lambda: None)
    monkeypatch.setattr(app.integrations.mobile, "stop", lambda: None)
    c = app.app.test_client()
    assert c.post("/api/vr", json={"on": True}).get_json()["on"] is True and started == [1]
    assert app.config.settings()["vr"] is True
    assert c.post("/api/vr", json={"new_code": True}).get_json()["code"]
    assert c.post("/api/vr", json={"on": False}).get_json()["on"] is False and started == [1, 0]


def test_the_vr_wiring_reaches_the_phone_app_server():
    from nova.core.app import vr_link
    assert app.integrations.mobile.on_hear is vr_link.vr_hear and app.integrations.mobile.model is vr_link.vr_model


def test_vr_names_shadow_no_other_app_name():
    # app.<name> is answered from one home module: a VR "speak" once replaced voice_io.speak for every caller
    from nova.core.app import vr_link
    mine = {n for n, mod in app._HOME.items() if mod is vr_link}
    for other in app._MODULES.values():
        if other is not vr_link:
            assert not mine & set(vars(other)), other.__name__
