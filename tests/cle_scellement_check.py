# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Claude, Anthropic).
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

"""Verification de la cle de scellement chiffree en secret Docker (lot 1, criteres 1 et 4).

Execute dans l'API de la pile de test, ou les secrets sont montes en lecture seule dans /run/secrets.
"""
import io
import base64
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/app")

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail) if detail else ""))


def call(method, path, body=None, token=None, base=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request((base or B) + path, data=json.dumps(body).encode() if body is not None else None,
                                 method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=60)
        return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


from app import signing  # noqa: E402

print("== Secret Docker en lecture seule et absence de cle dans /certs ==")
cle = signing.KEY_PATH
phrase = signing.KEY_PASSPHRASE_FILE
show("cle de scellement declaree dans /run/secrets", cle.startswith("/run/secrets/") and os.path.isfile(cle), cle)
show("phrase de passe declaree dans /run/secrets", phrase.startswith("/run/secrets/") and os.path.isfile(phrase), phrase)
contenu_avant = open(cle, "rb").read()
phrase_avant = open(phrase, "rb").read()
show("cle PKCS#8 chiffree (pas de cle en clair)",
     contenu_avant.startswith(b"-----BEGIN " + b"ENCRYPTED PRIVATE KEY-----"))
st_cle, st_phrase = os.stat(cle), os.stat(phrase)
show("secrets possedes par kikan (10001) et mode 600",
     st_cle.st_uid == 10001 and st_phrase.st_uid == 10001
     and stat.S_IMODE(st_cle.st_mode) == 0o600 and stat.S_IMODE(st_phrase.st_mode) == 0o600,
     (st_cle.st_uid, oct(stat.S_IMODE(st_cle.st_mode)), st_phrase.st_uid, oct(stat.S_IMODE(st_phrase.st_mode))))
ecriture_refusee = False
try:
    with open(cle, "ab"):
        pass
except OSError:
    ecriture_refusee = True
show("secret Docker en lecture seule (ecriture refusee)", ecriture_refusee)
show("aucune cle privee dans /certs avant scellement",
     not any(b"PRIVATE KEY" in open(os.path.join(signing.CERT_DIR, n), "rb").read()
             for n in os.listdir(signing.CERT_DIR) if os.path.isfile(os.path.join(signing.CERT_DIR, n))))

print("== Scellement DEMO-001 ==")
from reportlab.pdfgen import canvas  # noqa: E402
tampon = io.BytesIO()
page = canvas.Canvas(tampon)
page.drawString(72, 720, "Document fictif DEMO-001")
page.save()
scelle = signing.seal_pdf(tampon.getvalue(), reason="Test DEMO-001", name="DEMO-001")
show("PDF scelle DEMO-001 emis", scelle.startswith(b"%PDF") and len(scelle) > 1000, len(scelle))
from pyhanko.keys import load_cert_from_pemder  # noqa: E402
from pyhanko.pdf_utils.reader import PdfFileReader  # noqa: E402
from pyhanko.sign.validation import validate_pdf_signature  # noqa: E402
from pyhanko_certvalidator import ValidationContext  # noqa: E402
from pypdf import PdfReader  # noqa: E402
show("texte DEMO-001 lisible apres scellement",
     "DEMO-001" in PdfReader(io.BytesIO(scelle)).pages[0].extract_text())
signature = PdfFileReader(io.BytesIO(scelle)).embedded_signatures[0]
racine = load_cert_from_pemder(signing.CERT_PATH)
etat = validate_pdf_signature(signature, ValidationContext(trust_roots=[racine], allow_fetching=False))
show("signature PAdES intacte, valide et approuvee", etat.intact and etat.valid and etat.trusted, etat.summary())
show("aucune cle privee dans /certs apres scellement",
     not any(b"PRIVATE KEY" in open(os.path.join(signing.CERT_DIR, n), "rb").read()
             for n in os.listdir(signing.CERT_DIR) if os.path.isfile(os.path.join(signing.CERT_DIR, n))))
show("secret Docker inchange apres scellement",
     open(cle, "rb").read() == contenu_avant and open(phrase, "rb").read() == phrase_avant)
show("certificat present dans /certs", os.path.isfile(signing.CERT_PATH))

print("== Refus HTTP 503 avec un secret fictif invalide ==")
tmp = tempfile.mkdtemp(prefix="kikan-503-")
proc = None
sortie_api = ""
marqueur = "Phrase-fausse-ZZ-HTTP-2026"
try:
    tmp_certs = os.path.join(tmp, "certs")
    os.mkdir(tmp_certs)
    tmp_key = os.path.join(tmp, "kikan-sign-key.pem")
    shutil.copyfile(cle, tmp_key)
    tmp_phrase = os.path.join(tmp, "kikan-sign-key-passphrase")
    with open(tmp_phrase, "w", encoding="ascii") as f:
        f.write(phrase_avant.decode("ascii"))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = os.environ.copy()
    env.update({"KIKAN_CERT_DIR": tmp_certs, "KIKAN_SIGN_KEY_PATH": tmp_key,
                "KIKAN_SIGN_KEY_PASSPHRASE_FILE": tmp_phrase, "KIKAN_TSA_URL": "",
                "KIKAN_SCHEDULER": "0", "KIKAN_ENV": "development"})
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port),
         "--no-server-header", "--no-proxy-headers"],
        cwd="/app", env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    base2 = f"http://127.0.0.1:{port}"
    pret = False
    for _ in range(80):
        try:
            with urllib.request.urlopen(base2 + "/health", timeout=2) as r:
                pret = r.status == 200
                break
        except OSError:
            if proc.poll() is not None:
                break
            time.sleep(0.25)
    show("deuxieme API demarree avec des copies valides du secret", pret)
    req = urllib.request.Request(base2 + "/auth/login",
                                 data=json.dumps({"username": ADMIN, "password": ADMIN_PW}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        jeton = json.loads(r.read())["access_token"]
    s, b = call("POST", "/entites", {"code": "ZZ503-E", "nom": "ZZ503 Entite"}, token=jeton, base=base2)
    ent = json.loads(b) if s == 201 else {}
    s, b = call("POST", "/users", {"prenom": "ZZ503", "nom": "Test", "matricule": "ZZ503-U1", "statut": "actif",
                                   "entite_id": ent.get("id")}, token=jeton, base=base2)
    usr = json.loads(b) if s == 201 else {}
    s, b = call("POST", "/assets", {"type": "PC", "marque": "ZZ503", "modele": "M1", "numero_serie": "ZZ503-SN1",
                                    "statut": "stock"}, token=jeton, base=base2)
    act = json.loads(b) if s == 201 else {}
    s, b = call("POST", "/assignments", {"user_id": usr.get("id"), "asset_ids": [act.get("id")] if act else [],
                                         "sans_charte": True}, token=jeton, base=base2)
    asg = json.loads(b) if s == 201 else {}
    os.remove(tmp_key)
    with open(tmp_phrase, "w", encoding="ascii") as f:
        f.write(marqueur + "\n")
    s_etat, b_etat = call("GET", "/parametres/etat", token=jeton, base=base2)
    etat_503 = json.loads(b_etat) if s_etat == 200 else {}
    show("etat apres retrait du secret : HTTP 200, certificat et secret absents",
         s_etat == 200 and etat_503.get("certificat") is None
         and etat_503.get("secret") == {"etat": "absent", "certificat_correspond": None, "cle_en_clair": False},
         f"HTTP {s_etat}")
    from PIL import Image, ImageDraw  # noqa: E402
    img = Image.new("RGBA", (1000, 400), (0, 0, 0, 0))
    ImageDraw.Draw(img).line([(100, 300), (250, 110), (380, 300), (520, 130), (700, 290), (860, 150)],
                             fill=(17, 17, 17, 255), width=7)
    tampon = io.BytesIO()
    img.save(tampon, "PNG")
    payload = {"consent": True, "signature_image": "data:image/png;base64," + base64.b64encode(tampon.getvalue()).decode(),
               "strokes": 4, "duration_ms": 1800}
    statut, corps = call("POST", f"/assignments/{asg.get('id', 0)}/sign", payload, token=jeton, base=base2)
    corps = corps.decode()
    show("scellement apres retrait du secret : HTTP 503", statut == 503, statut)
    try:
        detail_503 = json.loads(corps).get("detail")
    except ValueError:
        detail_503 = None
    show("corps 503 uniforme et sans secret",
         detail_503 == signing.MESSAGE_SCELLEMENT_INDISPONIBLE
         and marqueur not in corps and "PRIVATE KEY" not in corps, corps[:160])
    show("aucun certificat ni cle cree dans le dossier temporaire",
         not os.listdir(tmp_certs) and not os.path.exists(os.path.join(tmp_certs, "kikan-key.pem")))
finally:
    if proc is not None:
        proc.terminate()
        try:
            sortie_api, _ = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            sortie_api, _ = proc.communicate(timeout=5)
    else:
        sortie_api = ""
    shutil.rmtree(tmp, ignore_errors=True)
show("journal HTTP du refus sans phrase ni cle",
     "Scellement refuse" in sortie_api and marqueur not in sortie_api and "BEGIN" not in sortie_api,
     sortie_api[-200:])

print("== Droits : compte sans administration informatique ==")
s, b = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
ADM = json.loads(b)["access_token"] if s == 200 else None
show("connexion administrateur", ADM is not None, f"HTTP {s}")
s, b = call("GET", "/parametres/etat", token=ADM)
etat_http = json.loads(b) if s == 200 else {}
show("etat HTTP : secret present et concordant, aucune cle en clair",
     s == 200 and etat_http.get("secret") == {"etat": "present", "certificat_correspond": True, "cle_en_clair": False},
     f"HTTP {s}")
PW = "Cle-Test-Passw0rd-2026"
nom = "sec_cle_rh"
s, b = call("POST", "/auth/accounts", {"username": nom, "password": PW, "role": "rh", "portee_globale": True}, ADM)
if s == 409:
    accs = json.loads(call("GET", "/auth/accounts", token=ADM)[1])
    aid = next(a["id"] for a in accs if a["username"] == nom)
    call("PUT", f"/auth/accounts/{aid}", {"actif": True, "role": "rh", "password": PW, "portee_globale": True}, ADM)
else:
    aid = json.loads(b)["id"]
s, b = call("POST", "/auth/login", {"username": nom, "password": PW})
RH = json.loads(b)["access_token"] if s == 200 else None
show("compte RH cree", RH is not None, f"HTTP {s}")
show("RH : GET /parametres/etat refuse (403)", call("GET", "/parametres/etat", token=RH)[0] == 403)
show("RH : POST /parametres/horodatage/essai refuse (403)",
     call("POST", "/parametres/horodatage/essai", {}, RH)[0] == 403)
call("PUT", f"/auth/accounts/{aid}", {"actif": False}, ADM)
print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
