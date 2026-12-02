"""Nova in VR (Meta Quest browser, WebXR): her 3D model, push-to-talk and her voice for the headset, and the ⚙ switch.

The headset uses the iPhone app's server and pairing (integrations.mobile); nova/core/vr.py adds the home-network
HTTPS listener it reaches it through. Steps for the user: docs/nova-in-vr.md.
"""
import numpy as np
from flask import jsonify

from nova.core import characters, vr
from nova.core.app import api
from nova.log import log_exception

VR_GAP = 0.15          # seconds of quiet between her sentences in the headset


def vr_model():
    """The chosen character's 3D model for the VR page (like /api/model): name, fit, faces; "path" = model.vrm."""
    from nova.avatar import body
    ch = characters.get(config.settings().get("character"))
    path = characters.model_path(ch)
    style = body.character_style(ch["id"])
    return {"id": ch["id"], "name": ch["name"], "path": path,
            "vrm": f"/m/model.vrm?v={path.stat().st_mtime_ns}" if path else None,
            "fit": ch["model"]["fit"], "style": {"size": style["size"], "faces": style["faces"]}}


def vr_hear(audio):
    """A push-to-talk recording -> the words, or "" for noise. Uses the laptop's own Whisper (nothing leaves it)."""
    w = voice_io.whisper
    if not w:
        return ""
    from nova.audio import voice
    text = w._transcribe(audio, voice.whisper.WHISPER_HINT, strict=True)
    conversation.task_log(f"VR heard: {text[:200]!r} ({w.timing_note()})")
    return text


def vr_speak(text):
    """Her answer in her character's natural voice -> (samples, rate), or None (no Kokoro: the headset's own voice)."""
    neural = voice_io.mouth.neural
    if not neural:
        return None
    from nova.audio import voice
    parts, rate = [], 24000
    try:
        for sentence in voice.Mouth._sentences(voice.wording._clean_for_speech(text)):
            samples, rate = neural.synth(sentence)
            parts += [np.asarray(samples, dtype=np.float32), np.zeros(int(VR_GAP * rate), np.float32)]
    except Exception:
        log_exception("vr.speak")
        return None
    return (np.concatenate(parts), rate) if parts else None


vr_lan = None          # the headset's HTTPS listener (made at the bottom, once integrations is imported)


def vr_info():
    on = bool(config.settings().get("vr"))
    return {"on": on, "running": bool(vr_lan and vr_lan.running()), "urls": vr_lan.urls() if vr_lan and on else [],
            "code": integrations.mobile.pairing(), "devices": integrations.mobile.devices(),
            "error": vr_lan.error if vr_lan else "", "port": vr.PORT}


def vr_start():
    """Switch the headset's way in on (the paired-device server's worker too)."""
    integrations.mobile.start()
    return vr_lan.start()


def vr_stop():
    vr_lan.stop()
    if not config.settings().get("mobile"):
        integrations.mobile.stop()       # (only if the iPhone app isn't using it)


@api.app.get("/api/vr")
def vr_get():
    return jsonify(vr_info())


@api.app.post("/api/vr")
def vr_set():
    """⚙ Nova in VR: switch on/off, a new pairing code (the same codes as the iPhone app)."""
    body = api._body()
    if "on" in body:
        s = config.settings()
        s["vr"] = body["on"] is True
        config.save_settings(s)
        if s["vr"] and not vr_start():
            return jsonify(error=f"Couldn't open the headset's address: {vr_lan.error}", **vr_info()), 500
        if not s["vr"]:
            vr_stop()
    if body.get("new_code") is True:
        if not vr_lan.running():
            return jsonify(error="Switch Nova in VR on first.", **vr_info()), 400
        integrations.mobile.new_pair_code()
    if "remove" in body:
        integrations.mobile.remove(str(body["remove"]))
    return jsonify(vr_info())


# Used only when a function runs; imported last so each module is complete before its siblings load.
from nova.core.app import config, conversation, integrations, voice_io  # noqa: E402

integrations.mobile.on_hear, integrations.mobile.on_speak, integrations.mobile.model = vr_hear, vr_speak, vr_model
vr_lan = vr.LanServer(integrations.mobile.app)
