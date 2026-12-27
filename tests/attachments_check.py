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

"""Suite de tests du lot G3 : pieces jointes transversales, magic bytes, re-encodage Pillow, quotas, stockage et purge RGPD."""
import hashlib
import io
import json
import os
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

sys.path.insert(0, "/app")

from PIL import Image
from sqlmodel import Session, select
from app import filestore
from app.db import engine
from app.docname import jour_local
from app.models import Attachment, PurgeDocument, Setting, Ticket

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN_USER = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PASS = os.environ.get("TEST_ADMIN_PASSWORD", "ChangeMoi123!")

fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    tag = "PASS" if ok else "FAIL"
    print(f"{tag}  {name}" + (f" ({detail})" if detail else ""))


def call(method, path, body=None, token=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json", "X-Kikan-Request": "1"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(B + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read()
            return r.status, (json.loads(raw.decode("utf-8")) if raw else None), dict(r.headers)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw) if raw else None
        except Exception:
            payload = raw
        return e.code, payload, dict(e.headers)


def upload(path, filename, content, token, content_type="application/octet-stream"):
    boundary = "----KikanTestBoundary" + uuid.uuid4().hex
    parts = [
        f"--{boundary}\r\n".encode("ascii"),
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode("utf-8"),
        f"Content-Type: {content_type}\r\n\r\n".encode("ascii"),
        content,
        f"\r\n--{boundary}--\r\n".encode("ascii"),
    ]
    body = b"".join(parts)
    headers = {
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "X-Kikan-Request": "1",
        "Authorization": f"Bearer {token}",
    }
    req = urllib.request.Request(B + path, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw) if raw else None
        except Exception:
            payload = raw
        return e.code, payload


def download(path, token):
    req = urllib.request.Request(B + path, headers={"Authorization": f"Bearer {token}"}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, r.read(), {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        return e.code, e.read(), {k.lower(): v for k, v in e.headers.items()}


def make_jpeg_with_exif():
    img = Image.new("RGB", (32, 32), color=(29, 66, 138))
    exif = img.getexif()
    exif[0x010F] = "SecretPhoneModel"
    exif[0x0131] = "SecretSoftware"
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


def make_png():
    img = Image.new("RGB", (16, 16), color=(30, 120, 70))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def login(u, p):
    st, d, _ = call("POST", "/auth/login", {"username": u, "password": p})
    assert st == 200 and d and d.get("access_token"), f"Login {u} echoue: {st} {d}"
    return d["access_token"]


def main():
    tok_it = login(ADMIN_USER, ADMIN_PASS)
    call("POST", "/auth/accounts", {"username": "sec_pj_rh", "password": "TestPassword123!", "role": "rh"}, tok_it)
    tok_rh = login("sec_pj_rh", "TestPassword123!")

    # Creer un ticket de test
    st, tkt, _ = call("POST", "/tickets", {"nature_code": "panne_materiel", "titre": "ZZPJ Ticket PJ"}, tok_it)
    tid = tkt["id"]

    # 1. Rejets de formats interdits / magic bytes
    st, _ = upload(f"/tickets/{tid}/pieces-jointes", "mal.svg", b"<svg><script>alert(1)</script></svg>", tok_it, "image/svg+xml")
    show("Rejet SVG (422)", st == 422, f"got {st}")
    st, _ = upload(f"/tickets/{tid}/pieces-jointes", "page.html", b"<html><body>hi</body></html>", tok_it, "text/html")
    show("Rejet HTML (422)", st == 422, f"got {st}")
    st, _ = upload(f"/tickets/{tid}/pieces-jointes", "export.csv", b"=CMD()|1,2\n", tok_it, "text/csv")
    show("Rejet CSV (422)", st == 422, f"got {st}")
    st, _ = upload(f"/tickets/{tid}/pieces-jointes", "archive.zip", b"PK\x03\x04dummy", tok_it, "application/zip")
    show("Rejet ZIP (422)", st == 422, f"got {st}")
    st, _ = upload(f"/tickets/{tid}/pieces-jointes", "tool.exe", b"MZdummy", tok_it, "application/octet-stream")
    show("Rejet EXE (422)", st == 422, f"got {st}")
    st, _ = upload(f"/tickets/{tid}/pieces-jointes", "faux.png", b"NOT_A_PNG_AT_ALL", tok_it, "image/png")
    show("Rejet faux PNG magic bytes (422)", st == 422, f"got {st}")
    st, _ = upload(f"/tickets/{tid}/pieces-jointes", "binaire.txt", b"hello\x00world", tok_it, "text/plain")
    show("Rejet texte avec octet nul (422)", st == 422, f"got {st}")
    st, _ = upload(f"/tickets/{tid}/pieces-jointes", "bad.txt", b"\xff\xfe\xfd", tok_it, "text/plain")
    show("Rejet texte non UTF-8 (422)", st == 422, f"got {st}")
    st, _ = upload(f"/tickets/{tid}/pieces-jointes", "script.txt", b"\xef\xbb\xbf<svg onload=alert(1)>", tok_it, "text/plain")
    show("Rejet SVG avec BOM deguise en .txt (422)", st == 422, f"got {st}")

    # 2. Upload JPEG avec EXIF -> re-encodage retire EXIF + en-tetes securises au telechargement
    jpg_exif = make_jpeg_with_exif()
    show("JPEG de test contient bien EXIF avant upload", b"SecretPhoneModel" in jpg_exif)
    st, pj1 = upload(f"/tickets/{tid}/pieces-jointes", "photo_ecran.jpg", jpg_exif, tok_it, "image/jpeg")
    show("Upload JPEG reussi (201)", st == 201 and pj1["mime_type"] == "image/jpeg", str(pj1))

    st_dl, raw_dl, hdrs = download(f"/tickets/{tid}/pieces-jointes/{pj1['id']}", tok_it)
    show("Telechargement PJ : headers attachment, nosniff, no-store",
         st_dl == 200
         and "attachment;" in hdrs.get("content-disposition", "")
         and hdrs.get("x-content-type-options") == "nosniff"
         and "no-store" in hdrs.get("cache-control", ""),
         str(hdrs))
    show("Re-encodage Pillow retire EXIF et SHA-256 correspond",
         b"SecretPhoneModel" not in raw_dl and hashlib.sha256(raw_dl).hexdigest() == pj1["sha256"])

    # 3. Controle droits rh -> 403
    st_rh, _ = upload(f"/tickets/{tid}/pieces-jointes", "ok.txt", b"bonjour", tok_rh)
    st_rh_dl, _, _ = download(f"/tickets/{tid}/pieces-jointes/{pj1['id']}", tok_rh)
    show("Role rh refuse (403) sur upload et download PJ", st_rh == 403 and st_rh_dl == 403)

    # 4. Upload PDF, TXT et PNG jusqu'au quota de 5 fichiers, puis 6e refuse (409)
    nom_pdf = "Devis " + chr(0xE9) + "t" + chr(0xE9) + " 12" + chr(0x20AC) + ".pdf"  # accents et symbole hors latin-1
    st_pdf, pj_pdf = upload(f"/tickets/{tid}/pieces-jointes", nom_pdf, b"%PDF-1.4\n%%EOF\n", tok_it, "application/pdf")
    st_txt, _ = upload(f"/tickets/{tid}/pieces-jointes", "journal.log", b"ligne 1\nligne 2\n", tok_it, "text/plain")
    st_p3, _ = upload(f"/tickets/{tid}/pieces-jointes", "img3.png", make_png(), tok_it, "image/png")
    st_p4, _ = upload(f"/tickets/{tid}/pieces-jointes", "img4.png", make_png(), tok_it, "image/png")
    st_p6, _ = upload(f"/tickets/{tid}/pieces-jointes", "img6.png", make_png(), tok_it, "image/png")
    show("Upload PDF/LOG/PNG ok et 6e fichier refuse (409)",
         st_pdf == 201 and st_txt == 201 and st_p3 == 201 and st_p4 == 201 and st_p6 == 409,
         f"st={st_pdf},{st_txt},{st_p3},{st_p4},{st_p6}")
    # Nom accentue conserve (le symbole euro devient _), servi en UTF-8 par filename* avec un repli ASCII : plus de 500 en latin-1.
    attendu = "Devis " + chr(0xE9) + "t" + chr(0xE9) + " 12_.pdf"
    st_dl_pdf, _, hdrs_pdf = download(f"/tickets/{tid}/pieces-jointes/{pj_pdf['id']}", tok_it)
    cd_pdf = hdrs_pdf.get("content-disposition", "")
    show("PJ au nom accentue : nom conserve, telechargement 200 avec filename* UTF-8 et repli ASCII",
         pj_pdf.get("display_name") == attendu and st_dl_pdf == 200 and cd_pdf.isascii()
         and "filename*=UTF-8''" + urllib.parse.quote(attendu, safe="") in cd_pdf and 'filename="Devis ete 12_.pdf"' in cd_pdf,
         ascii((pj_pdf.get("display_name"), st_dl_pdf, cd_pdf)))

    # 5. Suppression manuelle d'une PJ + verification stockage status/test
    st_del, _, _ = call("DELETE", f"/tickets/{tid}/pieces-jointes/{pj_pdf['id']}", token=tok_it)
    show("Suppression manuelle PJ (204)", st_del == 204)
    st_st, status_data, _ = call("GET", "/storage/status", token=tok_it)
    st_tst, test_data, _ = call("POST", "/storage/pieces-jointes/test", {}, tok_it)
    show("Endpoint /storage/status expose pieces_jointes et test PJ OK",
         st_st == 200 and "pieces_jointes" in status_data and st_tst == 200 and test_data.get("ok") is True)

    # 6. Purge RGPD : anonymisation ticket -> PJ en quarantaine A_PURGER/, restauration REFUSEE (409), suppression definitive
    call("POST", f"/tickets/{tid}/statut", {"statut": "en_cours"}, tok_it)
    call("POST", f"/tickets/{tid}/statut", {"statut": "resolu"}, tok_it)
    call("POST", f"/tickets/{tid}/statut", {"statut": "ferme"}, tok_it)
    with Session(engine) as s:
        tk = s.get(Ticket, tid)
        tk.ferme_le = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=800)
        s.add(tk)
        s.commit()

    st_p, res_p, _ = call("POST", "/rgpd/purge-tickets", {"ids": [tid]}, tok_it)
    show("Purge ticket clos avec PJ reussie", st_p == 200 and res_p.get("anonymises") == 1)

    with Session(engine) as s:
        restantes = s.exec(select(Attachment).where(Attachment.entity_type == "ticket", Attachment.entity_id == tid)).all()
        docs_pj = s.exec(select(PurgeDocument).where(PurgeDocument.type_doc == "piece_jointe")).all()
    show("Lignes Attachment supprimees et PJ deplacees en quarantaine A_PURGER/",
         len(restantes) == 0 and len(docs_pj) == 4 and all(d.statut == "quarantaine" and (d.reference_quarantaine or "").startswith("local:A_PURGER/") for d in docs_pj),
         f"rest={len(restantes)} docs={len(docs_pj)}")

    # Restauration depuis la quarantaine REFUSEE (409) pour les pieces jointes
    st_rest, _, _ = call("POST", "/rgpd/quarantaine/restaurer", {"ids": [docs_pj[0].id]}, tok_it)
    show("Restauration de quarantaine refusee pour une piece jointe (409)", st_rest == 409, f"got {st_rest}")

    # Suppression definitive apres echeance
    with Session(engine) as s:
        for d in s.exec(select(PurgeDocument).where(PurgeDocument.type_doc == "piece_jointe")).all():
            d.echeance = jour_local() - timedelta(days=1)
            s.add(d)
        s.commit()
    st_sup, sup_res, _ = call("POST", "/rgpd/quarantaine/supprimer", {}, tok_it)
    show("Suppression definitive des PJ echues en quarantaine", st_sup == 200 and sup_res.get("supprimes") == 4, str(sup_res))

    # 7. Plafond taille max depasse (413)
    call("PUT", "/parametres/tickets", {"cloture_auto_jours": 7, "delais_cibles_heures": {"faible": 120}, "pj_taille_max_mio": 1}, tok_it)
    _, t_big, _ = call("POST", "/tickets", {"nature_code": "autre", "titre": "ZZPJ Big"}, tok_it)
    # 1.1 Mio de texte
    st_413, _ = upload(f"/tickets/{t_big['id']}/pieces-jointes", "gros.txt", b"a" * (1024 * 1024 + 100), tok_it, "text/plain")
    show("Fichier depassant pj_taille_max_mio refuse (413)", st_413 == 413, f"got {st_413}")

    # 8. A25 : nombre maximal de pieces jointes par ticket (1 a 20, defaut 5)
    st_cfg0, cfg0, _ = call("GET", "/parametres/tickets", token=tok_it)
    show("A25 GET /parametres/tickets expose pj_max_par_ticket (defaut 5)",
         st_cfg0 == 200 and cfg0.get("pj_max_par_ticket") == 5, cfg0.get("pj_max_par_ticket"))
    st_set8, cfg8, _ = call("PUT", "/parametres/tickets", {"pj_max_par_ticket": 8}, tok_it)
    show("A25 reglage a 8 accepte", st_set8 == 200 and cfg8.get("pj_max_par_ticket") == 8,
         (st_set8, cfg8.get("pj_max_par_ticket") if isinstance(cfg8, dict) else cfg8))

    suf = uuid.uuid4().hex[:6]
    st_u, u_dem, _ = call("POST", "/users", {
        "matricule": f"ZZPJ-DEM-{suf}", "nom": "ZZPJ_DEM", "prenom": "ZZPJ",
        "email": f"zzpj.a25.{suf}@exemple.test",
    }, tok_it)
    assert st_u in (200, 201), (st_u, u_dem)
    st_pa, prov, _ = call("POST", f"/users/{u_dem['id']}/compte-demandeur", {"mode": "mot_de_passe"}, tok_it)
    assert st_pa == 201, (st_pa, prov)
    st_l, login_dem, _ = call("POST", "/auth/login", {"username": prov["username"],
                                                     "password": prov["mot_de_passe_provisoire"]})
    assert st_l == 200, (st_l, login_dem)
    st_ch, change_dem, _ = call("POST", "/auth/change-password", {
        "old_password": prov["mot_de_passe_provisoire"], "new_password": "NouveauMotDePassePJA252026!",
    }, login_dem["access_token"])
    assert st_ch == 200, (st_ch, change_dem)
    tok_dem = change_dem["access_token"]
    st_tok, tok_outil, _ = call("POST", "/integrations/tokens", {
        "nom": f"ZZPJ Outil {suf}", "source": f"zz_pj_{suf}",
        "droits": ["tickets_lecture", "tickets_ecriture"], "duree_jours": 30,
        "mode_strict": True, "usage": "outil", "portee_globale": True,
    }, tok_it)
    assert st_tok == 201, (st_tok, tok_outil)
    tok_v1 = tok_outil["jeton"]

    def verifier_limite(label, chemin, jeton, prefixe, catalogue):
        sts = []
        for i in range(8):
            st, _ = upload(chemin, f"{prefixe}-{i}.txt", f"contenu A25 {label} {i}".encode("utf-8"), jeton, "text/plain")
            sts.append(st)
        st9, body9 = upload(chemin, f"{prefixe}-9.txt", b"contenu A25 trop", jeton, "text/plain")
        detail = body9.get("detail") if isinstance(body9, dict) else str(body9)
        show(f"A25 {label} : 8 fichiers acceptes, 9e refuse 409 avec la valeur 8",
             sts == [201] * 8 and st9 == 409 and "8 pi" in str(detail) and "maximum" in str(detail),
             (sts, st9, detail))
        if catalogue is not None and sts and sts[0] == 201:
            catalogue.append(chemin.rsplit("/", 2)[0])

    st_t, t_agent, _ = call("POST", "/tickets", {"nature_code": "autre", "titre": f"ZZPJ A25 Agent {suf}"}, tok_it)
    assert st_t == 201, (st_t, t_agent)
    verifier_limite("agent", f"/tickets/{t_agent['id']}/pieces-jointes", tok_it, "agent", None)

    st_t, t_dem, _ = call("POST", "/tickets", {
        "nature_code": "autre", "titre": f"ZZPJ A25 Demandeur {suf}", "user_id": u_dem["id"],
    }, tok_it)
    assert st_t == 201, (st_t, t_dem)
    verifier_limite("demandeur", f"/tickets/{t_dem['id']}/pieces-jointes", tok_dem, "demandeur", None)

    st_t, t_api, _ = call("POST", "/tickets", {"nature_code": "autre", "titre": f"ZZPJ A25 API {suf}"}, tok_it)
    assert st_t == 201, (st_t, t_api)
    verifier_limite("jeton /v1", f"/v1/tickets/{t_api['reference']}/pieces-jointes", tok_v1, "v1", None)

    st_m, t_mail, _ = call("PUT", f"/v1/tickets/ZZPJ-A25-MAIL-{suf}", {
        "nature_code": "autre", "titre": f"ZZPJ A25 Mail {suf}", "canal": "email",
        "demandeur_email": f"zzpj.mail.{suf}@exemple.test",
    }, tok_v1)
    assert st_m in (200, 201), (st_m, t_mail)
    verifier_limite("e-mail entrant (canal email)", f"/v1/tickets/{t_mail['reference']}/pieces-jointes",
                    tok_v1, "mail", None)

    # 9. Baisse du reglage : les fichiers existants restent lisibles, seul un nouvel ajout est refuse.
    call("PUT", "/parametres/tickets", {"pj_max_par_ticket": 5}, tok_it)
    st_t, t_baisse, _ = call("POST", "/tickets", {
        "nature_code": "autre", "titre": f"ZZPJ A25 Baisse {suf}", "user_id": u_dem["id"],
    }, tok_it)
    assert st_t == 201, (st_t, t_baisse)
    ids_baisse = []
    for i in range(5):
        st, pj = upload(f"/tickets/{t_baisse['id']}/pieces-jointes", f"baisse-{i}.txt", b"texte conserve",
                        tok_dem, "text/plain")
        assert st == 201, (st, pj)
        ids_baisse.append(pj["id"])
    st_b3, _, _ = call("PUT", "/parametres/tickets", {"pj_max_par_ticket": 3}, tok_it)
    st_g, detail_baisse, _ = call("GET", f"/tickets/{t_baisse['id']}", token=tok_dem)
    st_dl, _, _ = download(f"/tickets/{t_baisse['id']}/pieces-jointes/{ids_baisse[0]}", tok_dem)
    st_b6, body_b6 = upload(f"/tickets/{t_baisse['id']}/pieces-jointes", "baisse-6.txt", b"refuse",
                            tok_dem, "text/plain")
    detail6 = body_b6.get("detail") if isinstance(body_b6, dict) else str(body_b6)
    show("A25 baisse a 3 : 5 fichiers conserves et lisibles, nouvel ajout refuse avec la valeur 3",
         st_b3 == 200 and st_g == 200 and len(detail_baisse.get("pieces_jointes", [])) == 5
         and detail_baisse.get("pj_max_par_ticket") == 3 and st_dl == 200
         and st_b6 == 409 and "3 pi" in str(detail6) and "maximum" in str(detail6),
         (st_b3, st_g, len(detail_baisse.get("pieces_jointes", [])), detail_baisse.get("pj_max_par_ticket"),
          st_dl, st_b6, detail6))

    # 10. Concurrence PostgreSQL : deux envois simultanes sur le meme ticket, jamais 9.
    call("PUT", "/parametres/tickets", {"pj_max_par_ticket": 8}, tok_it)
    st_t, t_conc, _ = call("POST", "/tickets", {"nature_code": "autre", "titre": f"ZZPJ A25 Concurrence {suf}"}, tok_it)
    assert st_t == 201, (st_t, t_conc)
    for i in range(7):
        st, _ = upload(f"/tickets/{t_conc['id']}/pieces-jointes", f"conc-{i}.txt", b"deja la", tok_it, "text/plain")
        assert st == 201, st
    barriere = threading.Barrier(2)
    res_conc = [None, None]

    def envoyer_conc(rang):
        barriere.wait()
        res_conc[rang] = upload(f"/tickets/{t_conc['id']}/pieces-jointes", f"conc-sim-{rang}.txt",
                                b"simultane", tok_it, "text/plain")

    fils = [threading.Thread(target=envoyer_conc, args=(rang,)) for rang in range(2)]
    for fil in fils:
        fil.start()
    for fil in fils:
        fil.join()
    codes_conc = sorted(r[0] for r in res_conc)
    st_g, detail_conc, _ = call("GET", f"/tickets/{t_conc['id']}", token=tok_it)
    show("A25 PostgreSQL : deux envois simultanes sur un ticket a 7 -> un 201, un 409, 8 fichiers jamais 9",
         codes_conc == [201, 409] and st_g == 200 and len(detail_conc.get("pieces_jointes", [])) == 8,
         (codes_conc, len(detail_conc.get("pieces_jointes", []))))

    # 11. Valeur illisible en base : 5, jamais 500.
    with Session(engine) as s:
        row = s.get(Setting, "pj_max_par_ticket")
        if row is None:
            s.add(Setting(key="pj_max_par_ticket", value="abc"))
        else:
            row.value = "abc"
        s.commit()
    st_ill, cfg_ill, _ = call("GET", "/parametres/tickets", token=tok_it)
    show("A25 valeur illisible en base -> 5, jamais 500",
         st_ill == 200 and cfg_ill.get("pj_max_par_ticket") == 5, (st_ill, cfg_ill.get("pj_max_par_ticket")))

    # 12. Plafond global de stockage conserve (taille par fichier deja verifiee en 7).
    call("PUT", "/parametres/tickets", {"pj_taille_max_mio": 5, "pj_plafond_global_mio": 10, "pj_max_par_ticket": 8},
         tok_it)
    st_t, t_cap, _ = call("POST", "/tickets", {"nature_code": "autre", "titre": f"ZZPJ A25 Plafond {suf}"}, tok_it)
    assert st_t == 201, (st_t, t_cap)
    gros_texte = b"a" * (4 * 1024 * 1024)
    st_cap = []
    for i in range(3):
        st, body = upload(f"/tickets/{t_cap['id']}/pieces-jointes", f"cap-{i}.txt", gros_texte, tok_it, "text/plain")
        st_cap.append((st, body.get("detail") if isinstance(body, dict) else ""))
    show("A25 plafond global de stockage toujours applique (507)",
         [s for s, _ in st_cap] == [201, 201, 507] and st_cap[2][1], st_cap)
    call("PUT", "/parametres/tickets", {
        "pj_max_par_ticket": cfg0.get("pj_max_par_ticket", 5),
        "pj_taille_max_mio": cfg0.get("pj_taille_max_mio", 5),
        "pj_plafond_global_mio": cfg0.get("pj_plafond_global_mio", 2048),
    }, tok_it)

    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
