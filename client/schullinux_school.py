"""Schulkonfiguration (Format 1): Prüfung und Serveridentität. Reine Standardbibliothek plus das Kommando openssl.

Dieselbe Datei prüft auf dem Server (onboarding.py) und auf dem Client (schullinux-client-setup), damit beide nie auseinanderlaufen.
Die Prüfung beweist Unversehrtheit und Zusammengehörigkeit der Angaben. Die Herkunft beweist sie nicht: Vertrauen entsteht durch den Weg,
auf dem die Datei kam (verifiziertes HTTPS oder ein vom Administrator kontrollierter Datenträger), siehe docs/ONBOARDING.md.
"""
import base64, hashlib, json, re, ssl, subprocess, tempfile, time
from pathlib import Path

FORMAT = 1
NAME = re.compile(r"[A-Za-z0-9.:-]{1,253}")
HEX64 = re.compile(r"[0-9a-f]{64}")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def _openssl(args, data=None):
    return subprocess.run(["openssl", *args], input=data, capture_output=True, timeout=15)


def spki_sha256_of_der(der):
    """SHA-256 des öffentlichen Schlüssels (SubjectPublicKeyInfo) eines DER-Zertifikats; leer bei Fehler."""
    pem = ssl.DER_cert_to_PEM_cert(der).encode()
    key = _openssl(["x509", "-noout", "-pubkey"], pem)
    if key.returncode != 0:
        return ""
    out = _openssl(["pkey", "-pubin", "-outform", "DER"], key.stdout)
    return hashlib.sha256(out.stdout).hexdigest() if out.returncode == 0 and out.stdout else ""


def spki_sha256(pem):
    return spki_sha256_of_der(ssl.PEM_cert_to_DER_cert(pem))


def verify(document, at=None):
    """Geprüfte Konfiguration (dict) oder ValueError mit verständlicher Meldung."""
    at = int(at if at is not None else time.time())
    if not isinstance(document, dict) or not isinstance(document.get("config"), dict) or not isinstance(document.get("signature"), str):
        raise ValueError("Die Schulkonfiguration ist unvollständig")
    config = document["config"]
    if config.get("format") != FORMAT:
        raise ValueError("Die Schulkonfiguration hat ein unbekanntes Format")
    try:
        server = config["server"]
        names, tls = server["names"], server["tls_sha256"]
        if not (isinstance(names, list) and names and all(isinstance(n, str) and NAME.fullmatch(n) for n in names)
                and HEX64.fullmatch(tls) and HEX64.fullmatch(server["tls_spki_sha256"])
                and 0 < int(server["https_port"]) < 65536 and 0 < int(server["agent_port"]) < 65536):
            raise ValueError
        ca_pem = config["agent_ca_pem"]
        if hashlib.sha256(ssl.PEM_cert_to_DER_cert(ca_pem)).hexdigest() != config["agent_ca_sha256"]:
            raise ValueError("Der Fingerabdruck der Zertifizierungsstelle passt nicht zur Konfiguration")
        if not (int(config["issued_at"]) - 300 <= at <= int(config["not_after"])):
            raise ValueError("Die Schulkonfiguration ist abgelaufen oder gehört in die Zukunft")
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(str(error) if isinstance(error, ValueError) and str(error) else "Die Schulkonfiguration ist ungültig") from None
    try:
        signature = base64.b64decode(document["signature"], validate=True)
    except ValueError:
        raise ValueError("Die Signatur der Schulkonfiguration ist ungültig") from None
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        (work / "ca.pem").write_text(ca_pem)
        pub = _openssl(["x509", "-in", str(work / "ca.pem"), "-noout", "-pubkey"])
        if pub.returncode != 0:
            raise ValueError("Zertifizierungsstelle nicht lesbar")
        (work / "pub.pem").write_bytes(pub.stdout)
        (work / "sig").write_bytes(signature)
        (work / "p").write_bytes(canonical(config))
        done = _openssl(["dgst", "-sha256", "-verify", str(work / "pub.pem"), "-signature", str(work / "sig"), str(work / "p")])
    if done.returncode != 0:
        raise ValueError("Die Signatur der Schulkonfiguration stimmt nicht: die Datei wurde verändert")
    return config


def identity_matches(config, der):
    """True, wenn das vorgewiesene Serverzertifikat zu den gespeicherten Pins passt: gleiches Zertifikat oder gleicher öffentlicher Schlüssel
    (der Schlüssel bleibt bei einer Erneuerung des Zertifikats mit demselben Schlüssel gleich)."""
    server = config["server"]
    if hashlib.sha256(der).hexdigest() == server["tls_sha256"]:
        return True
    return spki_sha256_of_der(der) == server["tls_spki_sha256"] != ""


P256_SPKI = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d030107034200")  # Kopf von SubjectPublicKeyInfo für EC P-256


def update_key_id(pem):
    """Kennung eines Update-Prüfschlüssels (gleiche Ableitung wie client/schullinux-updater key_id: Anfang des SHA-256 von SubjectPublicKeyInfo).
    Leer, wenn es kein EC-P-256-Schlüssel ist. Nur zum Vergleichen: Schlüssel aus der Schulkonfiguration werden nie installiert."""
    if isinstance(pem, str):
        pem = pem.encode()
    if not isinstance(pem, bytes) or len(pem) > 1024 or b"BEGIN PUBLIC KEY" not in pem:
        return ""
    try:
        out = _openssl(["pkey", "-pubin", "-outform", "DER"], pem)
    except (OSError, subprocess.SubprocessError):
        return ""
    der = out.stdout
    if out.returncode != 0 or len(der) != len(P256_SPKI) + 65 or not der.startswith(P256_SPKI):
        return ""
    return hashlib.sha256(der).hexdigest()[:16]


def config_update_key_ids(config):
    """(Kennungen der update_keys, Zahl ungültiger Einträge). Die Beschriftung "id" der Konfiguration zählt nicht, nur der Schlüssel selbst."""
    entries = config.get("update_keys")
    if not isinstance(entries, list):
        return set(), 1
    ids, bad = set(), 0
    for entry in entries:
        found = update_key_id(entry.get("public_key_pem")) if isinstance(entry, dict) else ""
        if found:
            ids.add(found)
        else:
            bad += 1
    return ids, bad


CODE_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # ohne 0, 1, I, L, O


def format_code(text):
    """Eingabe des Registrierungscodes: Großbuchstaben, nur gültige Zeichen, Bindestriche nach je vier Zeichen, höchstens 12 Zeichen.
    Einfügen aus der Zwischenablage (mit Leerzeichen, Bindestrichen, Kleinbuchstaben) ergibt dasselbe Ergebnis wie Tippen."""
    letters = [c for c in str(text).upper() if c in CODE_CHARS][:12]
    return "-".join("".join(letters[i:i + 4]) for i in range(0, len(letters), 4))


def code_complete(text):
    return len(format_code(text).replace("-", "")) == 12
