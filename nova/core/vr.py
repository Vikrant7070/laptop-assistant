"""Nova in VR: the Meta Quest browser opens https://<laptop>:5058/vr and sees her life-size (WebXR).

The page and its calls are the iPhone app's server (nova/core/mobile.py): the same pairing code, device keys,
cross-site refusal and "anything that changes the laptop asks Yes / No first". This module only adds a second way in:
an HTTPS listener on the home network, because a headset can't use Tailscale easily and WebXR + the microphone only
work on a secure (https) page.

Safety, on top of mobile.py's:
  * it is off until switched on in ⚙ (setting "vr"), and only listens while on;
  * only addresses from the home network (private, link-local or this laptop) are answered: anything else gets 403;
  * the certificate is self-signed (made here with Windows' own .NET, kept in the data folder): the headset's browser
    warns once and the user taps "Proceed". The pairing code is still needed before anything works.
"""
import base64
import io
import ipaddress
import json
import socket
import ssl
import subprocess
import threading
import wave

from nova import runtime, store
from nova.log import log_exception

PORT = 5058
RATE = 16000              # what Whisper wants
MAX_SECS = 30             # longest push-to-talk recording accepted

# Windows PowerShell 5.1 + .NET Framework 4.7.2 can make a self-signed certificate and export its key as PKCS#8,
# so no extra Python package (cryptography) or openssl is needed. Prints the certificate, then the key, as base64.
CERT_PS = r"""
$rsa = New-Object System.Security.Cryptography.RSACng 2048
$req = New-Object System.Security.Cryptography.X509Certificates.CertificateRequest('CN=Nova VR', $rsa,
  [System.Security.Cryptography.HashAlgorithmName]::SHA256, [System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
$san = New-Object System.Security.Cryptography.X509Certificates.SubjectAlternativeNameBuilder
$san.AddDnsName('localhost')
foreach ($ip in @(__IPS__)) { $san.AddIpAddress([System.Net.IPAddress]::Parse($ip)) }
$req.CertificateExtensions.Add($san.Build())
$cert = $req.CreateSelfSigned([DateTimeOffset]::Now.AddDays(-1), [DateTimeOffset]::Now.AddYears(5))
[Convert]::ToBase64String($cert.Export('Cert'))
[Convert]::ToBase64String($rsa.Key.Export([System.Security.Cryptography.CngKeyBlobFormat]::Pkcs8PrivateBlob))
"""


def lan_ips():
    """This laptop's home-network IPv4 addresses, the one with the internet route first. [] when offline."""
    found = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))           # (UDP: nothing is sent, it only picks the outgoing address)
            found.append(s.getsockname()[0])
    except OSError:
        pass  # intentional: offline - the host name lookup below may still find one
    try:
        found += [a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass  # intentional: no name lookup - keep what the route gave
    out = []
    for a in found:
        ip = ipaddress.ip_address(a)
        if ip.is_private and not ip.is_loopback and not ip.is_link_local and a not in out:
            out.append(a)
    return out


def home_network(addr):
    """May this caller use the VR listener? Only the home network (or this laptop itself)."""
    try:
        ip = ipaddress.ip_address((addr or "").split("%")[0])
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_private or ip.is_loopback or ip.is_link_local


def _pem(kind, b64):
    body = "\n".join(b64[i:i + 64] for i in range(0, len(b64), 64))
    return f"-----BEGIN {kind}-----\n{body}\n-----END {kind}-----\n"


def _run_ps(script):
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                          text=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout


def cert_files():
    s = store.current()
    return s.file("vr-cert.pem"), s.file("vr-key.pem"), s.file("vr-cert.json")


def ensure_cert(ips, run_ps=None):
    """(cert path, key path) for these addresses. Made again only when the laptop's address isn't in it any more
    (a new Wi-Fi, a new address from the router): the headset then warns once more."""
    cert, key, meta = cert_files()
    try:
        had = json.loads(meta.read_text(encoding="utf-8")).get("ips", [])
    except (OSError, ValueError):
        had = []
    if cert.exists() and key.exists() and set(ips) <= set(had):
        return cert, key
    for ip in ips:
        ipaddress.ip_address(ip)                 # (only real addresses ever reach the script)
    out = (run_ps or _run_ps)(CERT_PS.replace("__IPS__", ",".join(f"'{ip}'" for ip in ips))).split()
    if len(out) < 2:
        raise RuntimeError("Windows couldn't make the headset's security certificate.")
    cert.parent.mkdir(parents=True, exist_ok=True)
    cert.write_text(_pem("CERTIFICATE", out[-2]), encoding="ascii")
    key.write_text(_pem("PRIVATE KEY", out[-1]), encoding="ascii")
    meta.write_text(json.dumps({"ips": list(ips)}), encoding="utf-8")
    return cert, key


def pcm_audio(b64, rate=RATE):
    """The page's recording (base64 of 16-bit little-endian mono samples) -> float32 samples at 16 kHz for Whisper."""
    import numpy as np
    raw = base64.b64decode(b64 or "", validate=True)
    rate = int(rate or RATE)
    if not 8000 <= rate <= 96000:
        raise ValueError("odd sample rate")
    a = np.frombuffer(raw[:len(raw) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0
    a = a[:MAX_SECS * rate]
    if rate != RATE and len(a):
        n = int(len(a) * RATE / rate)
        a = np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a).astype(np.float32)
    return a


def wav_bytes(samples, rate):
    """float samples (-1..1) -> a WAV file the headset's browser can play."""
    import numpy as np
    pcm = (np.clip(np.asarray(samples, dtype=np.float32), -1, 1) * 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(rate))
        w.writeframes(pcm)
    return buf.getvalue()


class HomeOnly:
    """WSGI wrapper: callers from outside the home network get 403 before the app sees them."""

    def __init__(self, app):
        self.app = app

    def __call__(self, environ, start_response):
        if not home_network(environ.get("REMOTE_ADDR")):
            start_response("403 Forbidden", [("Content-Type", "text/plain")])
            return [b"Nova VR answers only on your home network."]
        return self.app(environ, start_response)


class LanServer:
    """The HTTPS listener for the headset. app: mobile.Mobile().app (its pages and /m/ calls)."""

    def __init__(self, app, port=PORT, run_ps=None):
        self.app, self.port, self.run_ps = app, port, run_ps
        self.server, self.error = None, ""
        self.lock = threading.Lock()

    def start(self):
        """Safe to call twice. False (and .error says why) when it couldn't start."""
        from werkzeug.serving import make_server
        with self.lock:
            if self.server:
                return True
            try:
                ips = lan_ips()
                if not ips:
                    raise RuntimeError("This laptop isn't on a Wi-Fi or home network right now.")
                cert, key = ensure_cert(ips, self.run_ps)
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                ctx.load_cert_chain(str(cert), str(key))
                self.server = make_server("0.0.0.0", self.port, HomeOnly(self.app), threaded=True, ssl_context=ctx)
            except Exception as e:
                log_exception("vr.start")
                self.error = str(e) or type(e).__name__
                return False
            self.error = ""
            runtime.spawn("vr.serve_forever", self.server.serve_forever)
            return True

    def stop(self):
        with self.lock:
            srv, self.server = self.server, None
        if srv:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass  # intentional: shutdown is best effort

    def running(self):
        return bool(self.server)

    def urls(self):
        return [f"https://{ip}:{self.port}/vr" for ip in lan_ips()]
