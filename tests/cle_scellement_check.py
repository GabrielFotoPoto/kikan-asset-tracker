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
import json
import os
import sys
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


def call(method, path, body=None, token=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(B + path, data=json.dumps(body).encode() if body is not None else None,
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

print("== Droits : compte sans administration informatique ==")
s, b = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
ADM = json.loads(b)["access_token"] if s == 200 else None
show("connexion administrateur", ADM is not None, f"HTTP {s}")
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
