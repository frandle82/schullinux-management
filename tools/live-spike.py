#!/usr/bin/python3
"""Machbarkeitstest Live-Ansicht: Bildschirm dieser X11-Sitzung per WebRTC im Browser zeigen.

Nur zum Testen: ohne TLS, zufällige Adresse, beendet sich nach 10 Minuten. Nicht installieren.
Aufruf in der angemeldeten Sitzung: python3 live-spike.py
"""
import faulthandler, os, re, secrets, socket, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT, LIFETIME = 8899, 600
PAGE = """<!doctype html><html lang="de"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Live-Test</title><video id="v" autoplay playsinline muted style="width:100%;background:#000"></video><p id="s">Verbinde …</p>
<script>
(async()=>{const pc=new RTCPeerConnection(),s=document.getElementById("s"),v=document.getElementById("v");
pc.addTransceiver("video",{direction:"recvonly"});
pc.ontrack=e=>v.srcObject=e.streams[0]||new MediaStream([e.track]);
await pc.setLocalDescription(await pc.createOffer());
await new Promise(ok=>{setTimeout(ok,2000);pc.onicegatheringstatechange=()=>pc.iceGatheringState==="complete"&&ok()});
const r=await fetch(location.pathname,{method:"POST",body:pc.localDescription.sdp});
if(!r.ok){s.textContent="Fehler: "+await r.text();return}
await pc.setRemoteDescription({type:"answer",sdp:await r.text()});
let last=0;setInterval(async()=>{let t="Verbindung: "+pc.connectionState;(await pc.getStats()).forEach(x=>{
if(x.type==="inbound-rtp"&&x.kind==="video"){t+=", "+(v.videoWidth||0)+"x"+(v.videoHeight||0)+", "+((x.framesDecoded||0)-last)/2+" Bilder/s";last=x.framesDecoded||0}});s.textContent=t},2000)})()
.catch(e=>document.getElementById("s").textContent="Fehler: "+e.message);
</script></html>"""


def step(text):
    print("Schritt:", text, flush=True)


def payload_type(sdp):
    """H.264-Nutzlasttyp des Browsers (Baseline, packetization-mode 1)."""
    for pt in re.findall(r"a=rtpmap:(\d+) H264/90000", sdp):
        fmtp = re.search(rf"a=fmtp:{pt} ([^\r\n]+)", sdp)
        if fmtp and "packetization-mode=1" in fmtp[1] and "profile-level-id=42" in fmtp[1]:
            return int(pt)
    raise ValueError("Browser bietet kein passendes H.264 an")


class Stream:
    def __init__(self):
        import gi
        for name in ("Gst", "GstWebRTC", "GstSdp"):
            gi.require_version(name, "1.0")
        from gi.repository import Gst, GstSdp, GstWebRTC
        self.Gst, self.sdp, self.rtc = Gst, GstSdp, GstWebRTC
        Gst.init(None)
        missing = [e for e in ("ximagesrc", "videoconvert", "videoscale", "x264enc", "h264parse", "rtph264pay",
                               "webrtcbin", "nicesrc", "dtlsenc", "srtpenc") if not Gst.ElementFactory.find(e)]
        if missing:
            raise SystemExit("Fehlende GStreamer-Elemente: " + ", ".join(missing))
        self.pipeline, self.lock = None, threading.Lock()

    def stop(self):
        if self.pipeline:
            self.pipeline.set_state(self.Gst.State.NULL)
            self.pipeline = None

    def answer(self, offer):
        Gst, rtc = self.Gst, self.rtc
        pt = payload_type(offer)
        step(f"Angebot erhalten, H.264-Typ {pt}")
        with self.lock:
            self.stop()
            self.pipeline = Gst.parse_launch(
                "webrtcbin name=w bundle-policy=max-bundle "
                "ximagesrc use-damage=0 ! video/x-raw,framerate=10/1 ! videoconvert ! videoscale add-borders=true ! "
                "video/x-raw,format=I420,width=1280,height=720,pixel-aspect-ratio=1/1 ! queue max-size-buffers=1 leaky=downstream ! "
                "x264enc tune=zerolatency speed-preset=ultrafast key-int-max=20 bitrate=2000 ! "
                "video/x-h264,profile=constrained-baseline ! h264parse ! "
                "rtph264pay config-interval=-1 aggregate-mode=zero-latency ! "
                f"application/x-rtp,media=video,encoding-name=H264,payload={pt} ! w.")
            web = self.pipeline.get_by_name("w")
            step("Aufnahme starten")
            self.pipeline.set_state(Gst.State.PLAYING)
            step("Angebot setzen")
            result, message = self.sdp.SDPMessage.new_from_text(offer)
            remote = rtc.WebRTCSessionDescription.new(rtc.WebRTCSDPType.OFFER, message)
            promise = Gst.Promise.new()
            web.emit("set-remote-description", remote, promise)
            promise.wait()
            step("Antwort erzeugen")
            promise = Gst.Promise.new()
            web.emit("create-answer", None, promise)
            promise.wait()
            reply = promise.get_reply()  # muss bestehen bleiben, solange die Antwort benutzt wird
            created = reply.get_value("answer") if reply else None
            if created is None:
                raise RuntimeError(f"Keine Antwort von webrtcbin: {reply.to_string() if reply else 'leer'}")
            step("Antwort setzen")
            promise = Gst.Promise.new()
            web.emit("set-local-description", created, promise)
            promise.wait()
            step("Adressen sammeln")
            end = time.monotonic() + 5
            while web.get_property("ice-gathering-state") != rtc.WebRTCICEGatheringState.COMPLETE and time.monotonic() < end:
                time.sleep(0.05)
            step("fertig")
            return web.get_property("local-description").sdp.as_text()


def main():
    faulthandler.enable()  # zeigt bei einem Absturz die betroffene Zeile
    print("Sitzungstyp:", os.environ.get("XDG_SESSION_TYPE"), "Anzeige:", os.environ.get("DISPLAY"), flush=True)
    stream, path = Stream(), f"/{secrets.randbelow(10**8):08d}"

    class Handler(BaseHTTPRequestHandler):
        def log_request(self, code="-", size="-"):
            if not self.path.startswith(("/favicon", "/apple-touch-icon")):
                print(f"{self.client_address[0]} {self.command} {self.path} -> {int(code)}", flush=True)

        def send(self, code, kind, text):
            data = text.encode()
            self.send_response(code)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self.send(*((200, "text/html", PAGE) if self.path == path else (404, "text/plain", "nicht gefunden")))

        def do_POST(self):
            size = int(self.headers.get("Content-Length") or 0)
            if self.path != path or not 0 < size <= 65536:
                return self.send(404, "text/plain", "nicht gefunden")
            try:
                self.send(200, "application/sdp", stream.answer(self.rfile.read(size).decode()))
            except Exception as error:  # Testwerkzeug: jede Ursache soll auf dem iPad sichtbar sein.
                print("Fehler:", error, flush=True)
                self.send(500, "text/plain", str(error))

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(("10.255.255.255", 1))
        address = probe.getsockname()[0]
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    threading.Timer(LIFETIME, server.shutdown).start()
    print(f"Auf dem iPad öffnen: http://{address}:{PORT}{path}\nEnde mit Strg+C (spätestens nach 10 Minuten).", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stream.stop()
        os._exit(0)  # der Ablauf-Timer soll das Beenden nicht aufhalten


if __name__ == "__main__":
    main()
