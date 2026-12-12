# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Apparence, modele PDF et chartes informatiques par l'API /v1 (lot 1a, partie 3 : 15 routes).

Couvre :
- GET /v1/branding et GET /v1/branding/icone (tout jeton authentifie) ;
- PUT /v1/parametres/icone et DELETE /v1/parametres/icone (informatique portee globale, 0c, idempotence) ;
- langue de l'instance : GET /v1/branding (langue) et PUT /v1/parametres/langue (informatique portee globale, 0c, idempotence) ;
- GET /v1/parametres/pdf, PUT /v1/parametres/pdf, GET /v1/parametres/pdf/apercu (png + pdf),
  GET/POST/DELETE /v1/parametres/pdf/logo (informatique portee globale, 0c, TOCTOU -> 409) ;
- GET /v1/chartes (minimise sans depose_par), POST /v1/chartes (globale et entite, simulation sans ecriture disque, 0c),
  POST /v1/chartes/{id}/archiver (0c, 409 deja archivee), GET /v1/chartes/{id}/fichier et /source (SHA-256, audit) ;
- securite : jeton outil refuse 403 sur les 7 ecritures, RH peut lire les chartes (403 ecriture et parametrage),
  portee limitee refusee sur parametrage global et charte globale (403) et 404 sur charte hors perimetre, audit.

Donnees fictives ZZ1A3* uniquement, etat initial des parametres restaure en fin d'execution. Ce fichier reste en ASCII.
"""
import base64
import hashlib
import io
import json
import os
import sys
import urllib.error
import urllib.request

from PIL import Image

sys.path.insert(0, "/app")

from sqlmodel import Session, select  # noqa: E402

from app import acces_remise, charte, filestore, pdf_template  # noqa: E402
from app.db import engine  # noqa: E402
from app.filestore import delete_document  # noqa: E402
from app.models import (Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, AuditLog,  # noqa: E402
                        Confirmation, Entite, Policy, Setting)
from app.langue import CLE_LANGUE  # noqa: E402
from app.routers.branding import ICON_KEY  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
SETTINGS_KEYS = (ICON_KEY, CLE_LANGUE, *pdf_template.TEXT_KEYS.values(), pdf_template.LOGO_KEY, acces_remise.KEY)
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:170] if detail else ""))


def call(method, path, payload=None, bearer=None, cookie=None, delegation=None):
    h = {"Content-Type": "application/json"}
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    if cookie:
        h["Cookie"] = "kikan_session=" + cookie
        h["X-Kikan-Request"] = "1"
    if delegation:
        h["X-Kikan-Delegation"] = delegation
    req = urllib.request.Request(B + path, data=json.dumps(payload).encode() if payload is not None else None, method=method,
                                 headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=60)
        status, body, ctype = r.status, r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        status, body, ctype = e.code, e.read(), e.headers.get("Content-Type", "")
    if "application/json" in ctype:
        try:
            return status, json.loads(body) if body else None
        except ValueError:
            return status, body
    return status, body


def login(user, pw):
    s, b = call("POST", "/auth/login", {"username": user, "password": pw})
    return b["access_token"] if s == 200 else None


def creer_jeton(adm_cookie, nom, source, droits, *, assistant=False, roles=None, entites=None):
    payload = {
        "nom": nom,
        "source": source,
        "droits": droits,
        "duree_jours": 30,
        "mode_strict": True,
        "usage": "assistant" if assistant else "outil",
        "portee_globale": entites is None,
    }
    if assistant:
        payload["roles_delegants"] = roles if roles is not None else ["informatique"]
    if entites is not None:
        payload["entites"] = entites
    s, b = call("POST", "/integrations/tokens", payload, cookie=adm_cookie)
    assert s == 201, (s, b)
    return b["id"], b["jeton"]


def creer_delegation(cookie, token_id):
    s, b = call("POST", "/delegations", {"token_id": token_id}, cookie=cookie)
    assert s == 201, (s, b)
    return b["delegation"]


def valider_confirmation(cookie, conf_id):
    s, carte = call("GET", "/confirmations/" + conf_id, cookie=cookie)
    assert s == 200, (s, carte)
    return call("POST", "/confirmations/" + conf_id + "/valider", {"empreinte": carte["empreinte"]}, cookie=cookie)


def make_png_b64(color=(20, 80, 160), size=(32, 32)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def fichiers_chartes_stockage():
    racine = os.path.join(filestore.LOCAL_ROOT, "chartes")
    if not os.path.isdir(racine):
        return set()
    trouves = set()
    for dossier, _, fichiers in os.walk(racine):
        for f in fichiers:
            trouves.add(os.path.relpath(os.path.join(dossier, f), racine))
    return trouves


def save_settings():
    with Session(engine) as s:
        return {k: (s.get(Setting, k).value if s.get(Setting, k) else None) for k in SETTINGS_KEYS}


def restore_settings(saved):
    with Session(engine) as s:
        for k, v in saved.items():
            row = s.get(Setting, k)
            if v is None:
                if row:
                    s.delete(row)
            else:
                if row:
                    row.value = v
                else:
                    s.add(Setting(key=k, value=v))
        s.commit()


def cleanup(saved_settings=None):
    if saved_settings is not None:
        restore_settings(saved_settings)
    with Session(engine) as s:
        for p in s.exec(select(Policy).where(Policy.titre.like("ZZ1A3%"))).all():
            for ref in (p.fichier_ref, p.source_ref):
                if ref:
                    delete_document(ref)
            s.delete(p)
        s.flush()
        for tok in s.exec(select(ApiToken).where(ApiToken.nom.like("ZZ1A3%"))).all():
            for c in s.exec(select(Confirmation).where(Confirmation.token_id == tok.id)).all():
                s.delete(c)
            s.flush()
            for d in s.exec(select(ApiDelegation).where(ApiDelegation.token_id == tok.id)).all():
                s.delete(d)
            for ts in s.exec(select(ApiTokenScope).where(ApiTokenScope.token_id == tok.id)).all():
                s.delete(ts)
            s.flush()
            s.delete(tok)
        s.flush()
        for acc in s.exec(select(Account).where(Account.username.like("zz1a3_%"))).all():
            for c in s.exec(select(Confirmation).where(Confirmation.account_id == acc.id)).all():
                s.delete(c)
            s.flush()
            for d in s.exec(select(ApiDelegation).where(ApiDelegation.account_id == acc.id)).all():
                s.delete(d)
            for sc in s.exec(select(AccountScope).where(AccountScope.account_id == acc.id)).all():
                s.delete(sc)
            s.flush()
            s.delete(acc)
        s.flush()
        for e in s.exec(select(Entite).where(Entite.code.like("ZZ1A3%"))).all():
            s.delete(e)
        s.commit()


def main():
    saved = save_settings()
    cleanup()
    try:
        adm = login(ADMIN, ADMIN_PW)
        assert adm, "connexion admin impossible"

        # Preparation : trois entites ZZ1A3A, ZZ1A3B, ZZ1A3C + un compte RH + un compte IT limite a ZZ1A3A
        s, e1 = call("POST", "/entites", {"code": "ZZ1A3A", "nom": "ZZ1A3 Entite A"}, cookie=adm)
        assert s in (200, 201), (s, e1)
        s, e2 = call("POST", "/entites", {"code": "ZZ1A3B", "nom": "ZZ1A3 Entite B"}, cookie=adm)
        assert s in (200, 201), (s, e2)
        s, e3 = call("POST", "/entites", {"code": "ZZ1A3C", "nom": "ZZ1A3 Entite C"}, cookie=adm)
        assert s in (200, 201), (s, e3)
        e1_id, e2_id = e1["id"], e2["id"]

        for uname, role, globale, scope_ids in (("zz1a3_rh", "rh", False, [e1_id]), ("zz1a3_it_lim", "informatique", True, [])):
            s, b = call("POST", "/auth/accounts", {"username": uname, "password": PW, "role": role,
                                                   "portee_globale": globale, "entites": scope_ids}, cookie=adm)
            assert s in (200, 201), (s, b)
        rh_cookie = login("zz1a3_rh", PW)
        it_lim_cookie = login("zz1a3_it_lim", PW)
        assert rh_cookie and it_lim_cookie

        droits_outil = ["parametrage_lecture", "chartes_lecture"]
        tous_droits = ["parametrage_lecture", "parametrage_ecriture", "parametrage_suppression",
                       "chartes_lecture", "chartes_ecriture"]
        tok_ass_id, tok_ass = creer_jeton(adm, "ZZ1A3 Assistant", "zz1a3_ass", tous_droits,
                                          assistant=True, roles=["informatique", "rh"])
        _, tok_outil = creer_jeton(adm, "ZZ1A3 Outil", "zz1a3_outil", droits_outil, assistant=False)
        _, tok_min = creer_jeton(adm, "ZZ1A3 Minimal", "zz1a3_min", ["referentiels_lecture"], assistant=False)
        tok_lim_id, tok_lim = creer_jeton(adm, "ZZ1A3 Limite", "zz1a3_lim", tous_droits,
                                          assistant=True, roles=["informatique"], entites=[e1_id])
        del_adm = creer_delegation(adm, tok_ass_id)
        del_rh = creer_delegation(rh_cookie, tok_ass_id)
        del_lim = creer_delegation(it_lim_cookie, tok_lim_id)

        img1 = make_png_b64((20, 80, 160), (48, 48))
        img2 = make_png_b64((180, 40, 40), (48, 48))
        md_content = "# Charte ZZ1A3\n\nRegles fictives d'utilisation du materiel.\n"
        md_b64 = base64.b64encode(md_content.encode("utf-8")).decode("ascii")
        md_content_v2 = "# Charte ZZ1A3 v2\n\nMise a jour fictive.\n"
        md_b64_v2 = base64.b64encode(md_content_v2.encode("utf-8")).decode("ascii")

        # 1. Branding lecture ouverte a tout jeton authentifie (meme sans droit parametrage)
        restore_settings({k: None for k in SETTINGS_KEYS})
        s, b = call("GET", "/v1/branding", bearer=tok_min)
        show("GET /v1/branding sans icone (tout jeton)", s == 200 and b == {"icone": None, "langue": "fr"}, (s, b))
        s, _ = call("GET", "/v1/branding/icone", bearer=tok_min)
        show("GET /v1/branding/icone absent -> 404", s == 404, s)

        # 2. Icone : outil refuse 403 meme en simulation ; RH refuse 403 ; portee limitee refusee 403
        s, _ = call("PUT", "/v1/parametres/icone?dry_run=true", {"image": img1}, bearer=tok_outil)
        show("PUT /v1/parametres/icone outil refuse 403", s == 403, s)
        s, _ = call("DELETE", "/v1/parametres/icone?dry_run=true", bearer=tok_outil)
        show("DELETE /v1/parametres/icone outil refuse 403", s == 403, s)
        s, _ = call("PUT", "/v1/parametres/icone?dry_run=true", {"image": img1}, bearer=tok_ass, delegation=del_rh)
        show("PUT /v1/parametres/icone RH refuse 403", s == 403, s)
        s, _ = call("PUT", "/v1/parametres/icone?dry_run=true", {"image": img1}, bearer=tok_lim, delegation=del_lim)
        show("PUT /v1/parametres/icone portee limitee refusee 403", s == 403, s)

        # Fichiers deguises / invalides sur icone et logo PDF -> 422
        svg_deguise = "data:image/png;base64," + base64.b64encode(b"<svg xmlns='http://www.w3.org/2000/svg'/>").decode("ascii")
        html_deguise = "data:image/png;base64," + base64.b64encode(b"<html><script>alert(1)</script></html>").decode("ascii")
        s_svg, _ = call("PUT", "/v1/parametres/icone?dry_run=true", {"image": svg_deguise}, bearer=tok_ass, delegation=del_adm)
        s_html, _ = call("POST", "/v1/parametres/pdf/logo?dry_run=true", {"image": html_deguise}, bearer=tok_ass, delegation=del_adm)
        show("Icone SVG deguise et logo HTML deguise refuses 422", s_svg == 422 and s_html == 422, (s_svg, s_html))

        # 3. Icone : simulation + carte sans base64 + validation + lecture + idempotence + suppression
        s, b = call("PUT", "/v1/parametres/icone?dry_run=true", {"image": img1}, bearer=tok_ass, delegation=del_adm)
        conf_id = b.get("confirmation", {}).get("id") if isinstance(b, dict) else None
        show("PUT /v1/parametres/icone simulation assistant", s == 200 and b["resultat"] == "modifie" and bool(conf_id), (s, b))
        s, carte = call("GET", "/confirmations/" + conf_id, cookie=adm)
        champs_carte = [l["champ"] for l in carte.get("recapitulatif", [])]
        show("Carte icone masque le base64 brut", s == 200 and "image" not in champs_carte and "sha256" in champs_carte, champs_carte)
        s, _ = valider_confirmation(adm, conf_id)
        show("Validation icone 0c", s == 200, s)

        s, b_brand = call("GET", "/v1/branding", bearer=tok_min)
        s_img, raw_png = call("GET", "/v1/branding/icone", bearer=tok_min)
        show("GET /v1/branding + /icone apres validation",
             s == 200 and b_brand["icone"] == hashlib.sha256(raw_png).hexdigest()[:16] and s_img == 200 and raw_png.startswith(b"\x89PNG"),
             (s, b_brand, s_img))

        s, b_idem = call("PUT", "/v1/parametres/icone?dry_run=true", {"image": img1}, bearer=tok_ass, delegation=del_adm)
        show("PUT /v1/parametres/icone idempotent (inchange, sans confirmation)",
             s == 200 and b_idem["resultat"] == "inchange" and "confirmation" not in b_idem, (s, b_idem))

        s, b_del = call("DELETE", "/v1/parametres/icone?dry_run=true", bearer=tok_ass, delegation=del_adm)
        conf_del = b_del.get("confirmation", {}).get("id") if isinstance(b_del, dict) else None
        show("DELETE /v1/parametres/icone simulation", s == 200 and b_del["resultat"] == "supprime" and bool(conf_del), (s, b_del))
        s, _ = valider_confirmation(adm, conf_del)
        s_after, _ = call("GET", "/v1/branding/icone", bearer=tok_min)
        show("DELETE /v1/parametres/icone validee -> 404 ensuite", s == 200 and s_after == 404, (s, s_after))

        # 3b. Langue de l'instance (#539) : lue dans /v1/branding ; ecriture assistant informatique sous 0c seulement
        s, b = call("GET", "/v1/branding", bearer=tok_min)
        show("GET /v1/branding : langue fr par defaut", s == 200 and b.get("langue") == "fr", (s, b))
        for etiquette, tok, deleg in (("outil", tok_outil, None), ("RH", tok_ass, del_rh), ("portee limitee", tok_lim, del_lim)):
            s, _ = call("PUT", "/v1/parametres/langue?dry_run=true", {"langue": "en"}, bearer=tok, delegation=deleg)
            show("PUT /v1/parametres/langue %s refuse 403" % etiquette, s == 403, s)
        for valeur in ("de", "", None, "EN"):
            s, _ = call("PUT", "/v1/parametres/langue?dry_run=true", {"langue": valeur}, bearer=tok_ass, delegation=del_adm)
            show("PUT /v1/parametres/langue %r refuse 422" % (valeur,), s == 422, s)
        s, _ = call("PUT", "/v1/parametres/langue?dry_run=true", {"langue": "en", "autre": 1}, bearer=tok_ass, delegation=del_adm)
        show("PUT /v1/parametres/langue champ inconnu refuse 422", s == 422, s)
        s, b = call("PUT", "/v1/parametres/langue?dry_run=true", {"langue": "en"}, bearer=tok_ass, delegation=del_adm)
        conf_langue = b.get("confirmation", {}).get("id") if isinstance(b, dict) else None
        show("PUT /v1/parametres/langue simulation assistant",
             s == 200 and b["resultat"] == "modifie" and b["langue"] == "en" and bool(conf_langue), (s, b))
        s, b = call("GET", "/v1/branding", bearer=tok_min)
        show("La simulation n'ecrit pas la langue", s == 200 and b.get("langue") == "fr", (s, b))
        s, carte = call("GET", "/confirmations/" + conf_langue, cookie=adm)
        show("Carte langue : un seul champ, la langue", s == 200 and [l["champ"] for l in carte.get("recapitulatif", [])] == ["langue"], carte)
        s, _ = valider_confirmation(adm, conf_langue)
        show("Validation langue 0c", s == 200, s)
        s, b = call("GET", "/v1/branding", bearer=tok_min)
        show("GET /v1/branding apres validation : langue en", s == 200 and b.get("langue") == "en", (s, b))
        s, b = call("GET", "/branding")
        show("GET /branding (page de connexion) : langue en", s == 200 and b.get("langue") == "en", (s, b))
        s, b_idem = call("PUT", "/v1/parametres/langue?dry_run=true", {"langue": "en"}, bearer=tok_ass, delegation=del_adm)
        show("PUT /v1/parametres/langue idempotent (inchange, sans confirmation)",
             s == 200 and b_idem["resultat"] == "inchange" and "confirmation" not in b_idem, (s, b_idem))
        restore_settings({CLE_LANGUE: None})

        # 4. Modele PDF : lecture (outil global ok, limitee 403, RH 403), modification 0c, TOCTOU, apercu PNG+PDF, logo
        s, b_pdf = call("GET", "/v1/parametres/pdf", bearer=tok_outil)
        show("GET /v1/parametres/pdf outil global ok", s == 200 and "inclure_acces" in b_pdf and b_pdf["logo"] is False, (s, b_pdf))
        s, _ = call("GET", "/v1/parametres/pdf", bearer=tok_lim, delegation=del_lim)
        show("GET /v1/parametres/pdf portee limitee refusee 403", s == 403, s)
        s, _ = call("GET", "/v1/parametres/pdf", bearer=tok_ass, delegation=del_rh)
        show("GET /v1/parametres/pdf RH refuse 403", s == 403, s)
        s, _ = call("PUT", "/v1/parametres/pdf?dry_run=true", {"organisation": "ZZ1A3"}, bearer=tok_outil)
        show("PUT /v1/parametres/pdf outil refuse 403", s == 403, s)

        # Caractere BiDi dans mentions refuse 422
        s, _ = call("PUT", "/v1/parametres/pdf?dry_run=true",
                    {"organisation": "ZZ1A3", "mentions": "ligne1\u202eligne2", "pied": "pied"},
                    bearer=tok_ass, delegation=del_adm)
        show("PUT /v1/parametres/pdf caractere BiDi refuse 422", s == 422, s)

        s, b_sim = call("PUT", "/v1/parametres/pdf?dry_run=true",
                        {"organisation": "ZZ1A3 Org", "mentions": "Ligne 1\nLigne 2", "pied": "ZZ1A3 Pied", "inclure_acces": True},
                        bearer=tok_ass, delegation=del_adm)
        conf_pdf = b_sim.get("confirmation", {}).get("id") if isinstance(b_sim, dict) else None
        show("PUT /v1/parametres/pdf simulation", s == 200 and b_sim["resultat"] == "modifie" and bool(conf_pdf), (s, b_sim))
        s, _ = valider_confirmation(adm, conf_pdf)
        s_read, b_after = call("GET", "/v1/parametres/pdf", bearer=tok_outil)
        show("PUT /v1/parametres/pdf validee + relue",
             s == 200 and s_read == 200 and b_after["organisation"] == "ZZ1A3 Org"
             and b_after["mentions"] == "Ligne 1\nLigne 2" and b_after["inclure_acces"] is True, (s, b_after))

        # Apercu PNG et PDF
        s_png, png_bytes = call("GET", "/v1/parametres/pdf/apercu?format=png", bearer=tok_outil)
        s_pdf, pdf_bytes = call("GET", "/v1/parametres/pdf/apercu?format=pdf", bearer=tok_outil)
        show("GET /v1/parametres/pdf/apercu png et pdf",
             s_png == 200 and png_bytes.startswith(b"\x89PNG") and s_pdf == 200 and pdf_bytes.startswith(b"%PDF"),
             (s_png, s_pdf))

        # Logo PDF : absent -> 404, POST 0c -> GET 200, TOCTOU, DELETE 0c -> GET 404
        s, _ = call("GET", "/v1/parametres/pdf/logo", bearer=tok_outil)
        show("GET /v1/parametres/pdf/logo absent -> 404", s == 404, s)
        s, _ = call("POST", "/v1/parametres/pdf/logo?dry_run=true", {"image": img1}, bearer=tok_outil)
        show("POST /v1/parametres/pdf/logo outil refuse 403", s == 403, s)
        s, b_logo = call("POST", "/v1/parametres/pdf/logo?dry_run=true", {"image": img1}, bearer=tok_ass, delegation=del_adm)
        conf_logo = b_logo["confirmation"]["id"]
        s, _ = valider_confirmation(adm, conf_logo)
        s_lget, logo_bytes = call("GET", "/v1/parametres/pdf/logo", bearer=tok_outil)
        show("POST /v1/parametres/pdf/logo 0c + GET", s == 200 and s_lget == 200 and logo_bytes.startswith(b"\x89PNG"), (s, s_lget))

        # TOCTOU sur logo PDF : simuler remplacement par img2, modifier entre-temps en base, valider -> 409
        s, b_toctou = call("POST", "/v1/parametres/pdf/logo?dry_run=true", {"image": img2}, bearer=tok_ass, delegation=del_adm)
        conf_toctou = b_toctou["confirmation"]["id"]
        with Session(engine) as db:
            row = db.get(Setting, pdf_template.LOGO_KEY)
            if row:
                db.delete(row)
                db.commit()
        s_t, _ = valider_confirmation(adm, conf_toctou)
        show("TOCTOU logo PDF -> 409 situation_modifiee", s_t == 409, s_t)

        # Remettre logo puis tester DELETE /v1/parametres/pdf/logo
        s, b_logo2 = call("POST", "/v1/parametres/pdf/logo?dry_run=true", {"image": img2}, bearer=tok_ass, delegation=del_adm)
        valider_confirmation(adm, b_logo2["confirmation"]["id"])
        s, b_ldel = call("DELETE", "/v1/parametres/pdf/logo?dry_run=true", bearer=tok_ass, delegation=del_adm)
        s_val, _ = valider_confirmation(adm, b_ldel["confirmation"]["id"])
        s_gone, _ = call("GET", "/v1/parametres/pdf/logo", bearer=tok_outil)
        show("DELETE /v1/parametres/pdf/logo 0c -> 404", s == 200 and s_val == 200 and s_gone == 404, (s, s_val, s_gone))

        # 5. Chartes : outil refuse en ecriture, RH refuse en ecriture, limite refuse sur charte globale
        depot_global = {"titre": "ZZ1A3 Charte Globale", "nom_fichier": "charte.md", "contenu_base64": md_b64}
        depot_ent_a = {"titre": "ZZ1A3 Charte A", "entite_code": "ZZ1A3A",
                       "nom_fichier": r"C:\Users\jdupont\charte_a.md", "contenu_base64": md_b64}
        depot_ent_b = {"titre": "ZZ1A3 Charte B", "entite_code": "ZZ1A3B", "nom_fichier": "charte_b.md", "contenu_base64": md_b64}
        depot_ent_c = {"titre": "ZZ1A3 Charte C", "entite_code": "ZZ1A3C", "nom_fichier": "charte_c.md", "contenu_base64": md_b64}

        s, _ = call("POST", "/v1/chartes?dry_run=true", depot_global, bearer=tok_outil)
        show("POST /v1/chartes outil refuse 403", s == 403, s)
        s, _ = call("POST", "/v1/chartes?dry_run=true", depot_global, bearer=tok_ass, delegation=del_rh)
        show("POST /v1/chartes RH refuse 403", s == 403, s)
        s, _ = call("POST", "/v1/chartes?dry_run=true", depot_global, bearer=tok_lim, delegation=del_lim)
        show("POST /v1/chartes globale portee limitee refusee 403", s == 403, s)
        s, _ = call("POST", "/v1/chartes?dry_run=true", depot_ent_b, bearer=tok_lim, delegation=del_lim)
        show("POST /v1/chartes entite hors perimetre -> 404", s == 404, s)

        # Fichiers deguises / invalides sur chartes : HTML nomme .pdf, base64 invalide, fichier trop gros -> 422 JSON
        html_pdf = base64.b64encode(b"<html><body>Pas un PDF</body></html>").decode("ascii")
        s_hpdf, _ = call("POST", "/v1/chartes?dry_run=true",
                         {"titre": "ZZ1A3 Faux PDF", "nom_fichier": "faux.pdf", "contenu_base64": html_pdf},
                         bearer=tok_ass, delegation=del_adm)
        s_b64, _ = call("POST", "/v1/chartes?dry_run=true",
                        {"titre": "ZZ1A3 Bad B64", "nom_fichier": "charte.md", "contenu_base64": "!!!pas-base64!!!"},
                        bearer=tok_ass, delegation=del_adm)
        trop_gros = base64.b64encode(b"A" * (charte.MAX_BYTES + 1024)).decode("ascii")
        s_big, b_big = call("POST", "/v1/chartes?dry_run=true",
                            {"titre": "ZZ1A3 Trop Gros", "nom_fichier": "gros.md", "contenu_base64": trop_gros},
                            bearer=tok_ass, delegation=del_adm)
        show("Charte HTML en .pdf, base64 invalide et fichier trop gros refuses 422 JSON",
             s_hpdf == 422 and s_b64 == 422 and s_big == 422 and isinstance(b_big, dict),
             (s_hpdf, s_b64, s_big))

        # Depot charte d'entite A (chemin Windows nettoye) : simulation sans ecriture en base NI sur stockage
        with Session(engine) as db:
            nb_avant = len(db.exec(select(Policy).where(Policy.titre.like("ZZ1A3%"))).all())
        stockage_avant_sim = fichiers_chartes_stockage()
        s, b_sim_a = call("POST", "/v1/chartes?dry_run=true", depot_ent_a, bearer=tok_lim, delegation=del_lim)
        with Session(engine) as db:
            nb_sim = len(db.exec(select(Policy).where(Policy.titre.like("ZZ1A3%"))).all())
        stockage_apres_sim = fichiers_chartes_stockage()
        conf_a = b_sim_a.get("confirmation", {}).get("id") if isinstance(b_sim_a, dict) else None
        show("POST /v1/chartes simulation sans ecriture base ni stockage",
             s == 200 and b_sim_a["resultat"] == "cree" and bool(conf_a)
             and nb_sim == nb_avant and stockage_apres_sim == stockage_avant_sim,
             (s, nb_avant, nb_sim, len(stockage_apres_sim - stockage_avant_sim)))
        s_ca, carte_a = call("GET", "/confirmations/" + conf_a, cookie=it_lim_cookie)
        nom_carte = {l["champ"]: l["valeur"] for l in carte_a.get("recapitulatif", [])}.get("nom_fichier")
        show("Chemin Windows nettoye sur la carte de confirmation charte",
             s_ca == 200 and nom_carte == "charte_a.md", (s_ca, nom_carte))
        s, b_val_a = valider_confirmation(it_lim_cookie, conf_a)
        policy_a_id = int(b_val_a["reference"]) if s == 200 else 0
        show("POST /v1/chartes entite A validee 0c", s == 200 and policy_a_id > 0, (s, b_val_a))

        s, b_sim_b = call("POST", "/v1/chartes?dry_run=true", depot_ent_b, bearer=tok_ass, delegation=del_adm)
        s_vb, b_val_b = valider_confirmation(adm, b_sim_b["confirmation"]["id"])
        policy_b_id = int(b_val_b["reference"]) if s_vb == 200 else 0
        show("POST /v1/chartes entite B validee 0c", s_vb == 200 and policy_b_id > 0, (s_vb, b_val_b))

        # Lecture liste par RH (portee A) : voit A (source_nom nettoye), pas B, jamais depose_par (RGPD)
        s, liste_rh = call("GET", "/v1/chartes", bearer=tok_ass, delegation=del_rh)
        ids_rh = {c["id"] for c in liste_rh} if isinstance(liste_rh, list) else set()
        charte_a_vue = next((c for c in liste_rh if c["id"] == policy_a_id), None) if isinstance(liste_rh, list) else None
        sans_depose_par = all("depose_par" not in c for c in liste_rh) if isinstance(liste_rh, list) else False
        show("GET /v1/chartes RH : voit A (source_nom nettoye), masque B, sans depose_par",
             s == 200 and policy_a_id in ids_rh and policy_b_id not in ids_rh
             and sans_depose_par and charte_a_vue and charte_a_vue["source_nom"] == "charte_a.md",
             (s, ids_rh, charte_a_vue))

        # Telechargement fichier PDF (RH ok) et source (reserve assistant informatique : 403 outil et RH, 200 IT, 404 hors perimetre)
        s_f, pdf_charte = call("GET", f"/v1/chartes/{policy_a_id}/fichier", bearer=tok_ass, delegation=del_rh)
        s_s_rh, _ = call("GET", f"/v1/chartes/{policy_a_id}/source", bearer=tok_ass, delegation=del_rh)
        s_s_out, _ = call("GET", f"/v1/chartes/{policy_a_id}/source", bearer=tok_outil)
        s_s_it, src_charte = call("GET", f"/v1/chartes/{policy_a_id}/source", bearer=tok_lim, delegation=del_lim)
        s_h1, _ = call("GET", f"/v1/chartes/{policy_b_id}/fichier", bearer=tok_ass, delegation=del_rh)
        s_h2, _ = call("GET", f"/v1/chartes/{policy_b_id}/source", bearer=tok_lim, delegation=del_lim)
        show("GET /v1/chartes/{id}/fichier ok RH, /source 403 outil+RH et 200 IT, 404 hors perimetre",
             s_f == 200 and pdf_charte.startswith(b"%PDF")
             and s_s_rh == 403 and s_s_out == 403
             and s_s_it == 200 and src_charte == md_content.encode("utf-8")
             and s_h1 == 404 and s_h2 == 404,
             (s_f, s_s_rh, s_s_out, s_s_it, s_h1, s_h2))

        # 404 sur policy_id inexistant (/fichier, /source, /archiver)
        s_nf1, _ = call("GET", "/v1/chartes/999999/fichier", bearer=tok_ass, delegation=del_adm)
        s_nf2, _ = call("GET", "/v1/chartes/999999/source", bearer=tok_ass, delegation=del_adm)
        s_nf3, _ = call("POST", "/v1/chartes/999999/archiver?dry_run=true", bearer=tok_ass, delegation=del_adm)
        show("404 sur policy_id inexistant (/fichier, /source, /archiver)",
             s_nf1 == 404 and s_nf2 == 404 and s_nf3 == 404, (s_nf1, s_nf2, s_nf3))

        # TOCTOU sur depot de charte : simuler par IT limite, deposer entre-temps par admin, valider -> 409 SANS orphelin stockage
        depot_ent_a_v2 = {"titre": "ZZ1A3 Charte A v2", "entite_code": "ZZ1A3A",
                          "nom_fichier": "charte_a_v2.md", "contenu_base64": md_b64_v2}
        s_t1, b_t1 = call("POST", "/v1/chartes?dry_run=true", depot_ent_a_v2, bearer=tok_lim, delegation=del_lim)
        s_t2, b_t2 = call("POST", "/v1/chartes?dry_run=true", depot_ent_a_v2, bearer=tok_ass, delegation=del_adm)
        s_tv2, b_tv2 = valider_confirmation(adm, b_t2["confirmation"]["id"])
        policy_a2_id = int(b_tv2["reference"]) if s_tv2 == 200 else 0
        stockage_avant_409 = fichiers_chartes_stockage()
        s_tv1, _ = valider_confirmation(it_lim_cookie, b_t1["confirmation"]["id"])
        stockage_apres_409 = fichiers_chartes_stockage()
        show("TOCTOU depot charte -> 409 sans aucun fichier orphelin sur le stockage",
             s_t1 == 200 and s_t2 == 200 and s_tv2 == 200 and s_tv1 == 409
             and stockage_apres_409 == stockage_avant_409,
             (s_t1, s_tv2, s_tv1, len(stockage_apres_409 - stockage_avant_409)))

        # TOCTOU sur archivage de charte : simuler par IT limite, archiver entre-temps par admin, valider -> 409
        s_ta1, b_ta1 = call("POST", f"/v1/chartes/{policy_a2_id}/archiver?dry_run=true", bearer=tok_lim, delegation=del_lim)
        s_ta2, b_ta2 = call("POST", f"/v1/chartes/{policy_a2_id}/archiver?dry_run=true", bearer=tok_ass, delegation=del_adm)
        s_tav2, _ = valider_confirmation(adm, b_ta2["confirmation"]["id"])
        s_tav1, _ = valider_confirmation(it_lim_cookie, b_ta1["confirmation"]["id"])
        show("TOCTOU archivage charte -> 409",
             s_ta1 == 200 and s_ta2 == 200 and s_tav2 == 200 and s_tav1 == 409,
             (s_ta1, s_ta2, s_tav2, s_tav1))

        # Archivage : outil 403, RH 403, hors perimetre 404, valide 0c, deja archivee 409
        s, _ = call("POST", f"/v1/chartes/{policy_b_id}/archiver?dry_run=true", bearer=tok_outil)
        show("POST /v1/chartes/{id}/archiver outil refuse 403", s == 403, s)
        s, _ = call("POST", f"/v1/chartes/{policy_b_id}/archiver?dry_run=true", bearer=tok_ass, delegation=del_rh)
        show("POST /v1/chartes/{id}/archiver RH refuse 403", s == 403, s)
        s, _ = call("POST", f"/v1/chartes/{policy_b_id}/archiver?dry_run=true", bearer=tok_lim, delegation=del_lim)
        show("POST /v1/chartes/{id}/archiver hors perimetre -> 404", s == 404, s)

        s, b_arch = call("POST", f"/v1/chartes/{policy_b_id}/archiver?dry_run=true", bearer=tok_ass, delegation=del_adm)
        s_va, _ = valider_confirmation(adm, b_arch["confirmation"]["id"])
        s_dup, _ = call("POST", f"/v1/chartes/{policy_b_id}/archiver?dry_run=true", bearer=tok_ass, delegation=del_adm)
        show("POST /v1/chartes/{id}/archiver 0c puis 409 deja archivee",
             s == 200 and s_va == 200 and s_dup == 409, (s, s_va, s_dup))

        # Plafond MAX_CHARTES_EN_ATTENTE (3) : 3 portees distinctes -> 200, 4e portee -> 429, remplacement -> 200
        s_p1, _ = call("POST", "/v1/chartes?dry_run=true", depot_global, bearer=tok_ass, delegation=del_adm)
        s_p2, _ = call("POST", "/v1/chartes?dry_run=true", depot_ent_a, bearer=tok_ass, delegation=del_adm)
        s_p3, _ = call("POST", "/v1/chartes?dry_run=true", depot_ent_b, bearer=tok_ass, delegation=del_adm)
        s_p4, _ = call("POST", "/v1/chartes?dry_run=true", depot_ent_c, bearer=tok_ass, delegation=del_adm)
        s_pr, _ = call("POST", "/v1/chartes?dry_run=true", depot_ent_a, bearer=tok_ass, delegation=del_adm)
        show("Plafond 3 depots charte en attente (4e -> 429, remplacement -> 200)",
             s_p1 == 200 and s_p2 == 200 and s_p3 == 200 and s_p4 == 429 and s_pr == 200,
             (s_p1, s_p2, s_p3, s_p4, s_pr))

        # Audit : telechargements et validations traces
        with Session(engine) as db:
            lectures = db.exec(select(AuditLog).where(
                AuditLog.action == "api_charte_lecture",
                AuditLog.target == f"chartes/{policy_a_id}",
            )).all()
            ecritures = db.exec(select(AuditLog).where(
                AuditLog.actor == "api:ZZ1A3 Assistant",
                AuditLog.action.in_(["api_charte_depot", "api_charte_archivage"]),
                AuditLog.confirme_par == ADMIN,
            )).all()
        show("Audit trace lectures chartes et validations 0c avec confirme_par",
             len(lectures) >= 2 and len(ecritures) >= 2, (len(lectures), len(ecritures)))
    finally:
        cleanup(saved)

    print(f"RESULTAT : {fails} echec(s)")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
