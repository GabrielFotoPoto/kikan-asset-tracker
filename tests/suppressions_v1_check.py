# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Controle HTTP du lot 1b-suppressions-et-reforme (6 routes /v1 sous confirmation prouvee 0c).

Couvre :
- matrice des droits et types de jetons (informatique autorise, rh et lecture 403, droit manquant 403,
  jeton outil 403 meme avec ?dry_run=true, assistant sans ?dry_run=true -> 403 confirmation_requise) ;
- portee limitee (404 uniforme sur objet hors perimetre ou inexistant, et sur tout un lot contenant
  un seul id hors perimetre ou inexistant ; fonctionnement dans le perimetre autorise) ;
- les 6 routes de bout en bout (simulation sans effet, carte minimisee sans nom/prenom/email/matricule/display_name,
  validation humaine, effet en base, relecture GET /v1/confirmations/{id}, traces audit_log post-commit) ;
- refus metier (salarie avec historique, materiel deja remis/affecte/reforme, ticket ferme ou sensible) ;
- concurrence TOCTOU (409 situation_modifiee, 0 ecriture, 0 fichier touche, 0 trace metier) et retrait de perimetre
  au clic (404 perimetre_retire), rejeu de clic (409) ;
- fichiers PJ sur disque (suppression effective apres clic, quarantaine lors de la suppression d'un salarie,
  intacts apres simulation et apres 409).

Donnees fictives ZZ1B* uniquement, nettoyees en fin d'execution. Ce fichier reste en ASCII strict.
"""
import io
import json
import os
import secrets
import sys
import urllib.error
import urllib.request
import uuid

sys.path.insert(0, "/app")

from PIL import Image  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import filestore  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import (  # noqa: E402
    Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, Asset, AssetStatus,
    Assignment, AssignmentAsset, Attachment, AuditLog, Besoin, Confirmation, Entite,
    PurgeDocument, Ticket, TicketComment, TicketSecurityDetail, User,
)
from app.suppressions_regles import DROITS as DROITS_1B  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Zz1b-Test-" + secrets.token_hex(6) + "!A"
TAG = "ZZ1B" + secrets.token_hex(3).upper()
SECRET_NOM = "NomConfidentiel" + TAG
SECRET_PRENOM = "PrenomConfidentiel" + TAG
SECRET_FILENAME = "FactureConfidentielle_" + TAG + ".png"

fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:170] if detail else ""))


def call(method, path, payload=None, *, bearer=None, cookie=None, delegation=None):
    h = {"Content-Type": "application/json"}
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    if cookie:
        h["Cookie"] = "kikan_session=" + cookie
        h["X-Kikan-Request"] = "1"
    if delegation:
        h["X-Kikan-Delegation"] = delegation
    req = urllib.request.Request(
        B + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        method=method,
        headers=h,
    )
    try:
        r = urllib.request.urlopen(req, timeout=30)
        status, body, ctype = r.status, r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        status, body, ctype = e.code, e.read(), e.headers.get("Content-Type", "")
    if "application/json" in ctype:
        try:
            return status, json.loads(body) if body else None
        except ValueError:
            return status, body
    return status, body


def upload_pj(ticket_id, filename, png_bytes, cookie):
    boundary = "----KikanZZ1B" + uuid.uuid4().hex
    parts = [
        f"--{boundary}\r\n".encode("ascii"),
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode("utf-8"),
        b"Content-Type: image/png\r\n\r\n",
        png_bytes,
        f"\r\n--{boundary}--\r\n".encode("ascii"),
    ]
    body = b"".join(parts)
    headers = {
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "Cookie": "kikan_session=" + cookie,
        "X-Kikan-Request": "1",
    }
    req = urllib.request.Request(B + f"/tickets/{ticket_id}/pieces-jointes", data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")


def download_pj(ticket_id, pj_id, cookie):
    req = urllib.request.Request(
        B + f"/tickets/{ticket_id}/pieces-jointes/{pj_id}",
        headers={"Cookie": "kikan_session=" + cookie, "X-Kikan-Request": "1"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def make_png(color=(30, 120, 70)):
    img = Image.new("RGB", (16, 16), color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def login(user, pw):
    s, b = call("POST", "/auth/login", {"username": user, "password": pw})
    assert s == 200, (user, s, b)
    return b["access_token"]


def creer_entite(cookie, code, nom):
    s, b = call("POST", "/entites", {"code": code, "nom": nom}, cookie=cookie)
    assert s in (200, 201), (code, s, b)
    return b["id"]


def creer_compte(cookie, username, role, entites=None):
    payload = {"username": username, "password": PW, "role": role, "email": f"{username}@zz1b.exemple.test"}
    if entites is not None:
        payload["entites"] = entites
    s, b = call("POST", "/auth/accounts", payload, cookie=cookie)
    assert s == 201, (username, s, b)
    return login(username, PW)


def creer_jeton(cookie, nom, source, droits, *, assistant=False, roles=None, entites=None):
    payload = {
        "nom": nom,
        "source": source,
        "droits": sorted(droits),
        "duree_jours": 30,
        "mode_strict": True,
        "usage": "assistant" if assistant else "outil",
        "portee_globale": entites is None,
    }
    if assistant:
        payload["roles_delegants"] = roles if roles is not None else ["informatique"]
    if entites is not None:
        payload["entites"] = entites
    s, b = call("POST", "/integrations/tokens", payload, cookie=cookie)
    assert s == 201, (nom, s, b)
    return b["id"], b["jeton"]


def deleguer(cookie, token_id):
    s, b = call("POST", "/delegations", {"token_id": token_id}, cookie=cookie)
    assert s == 201, (token_id, s, b)
    return b["delegation"]


def lire_carte(cookie, conf_id):
    s, carte = call("GET", "/confirmations/" + conf_id, cookie=cookie)
    assert s == 200, (conf_id, s, carte)
    return carte


def valider_conf(cookie, conf_id):
    carte = lire_carte(cookie, conf_id)
    return call("POST", "/confirmations/" + conf_id + "/valider", {"empreinte": carte["empreinte"]}, cookie=cookie)


def creer_salarie(cookie, suffix, entite_id, *, nom=None, prenom=None):
    payload = {
        "nom": nom or f"{TAG}Nom{suffix}",
        "prenom": prenom or f"{TAG}Prenom{suffix}",
        "matricule": f"{TAG}M{suffix}",
        "email": f"{TAG.lower()}.{suffix}@zz1b.exemple.test",
        "entite_id": entite_id,
    }
    s, b = call("POST", "/users", payload, cookie=cookie)
    assert s in (200, 201), (suffix, s, b)
    return b["id"]


def creer_materiel(cookie, suffix, entite_id):
    payload = {
        "type": "PC portable",
        "marque": "ZZ1BMarque",
        "modele": "ZZ1BModele",
        "numero_serie": f"{TAG}SN{suffix}",
        "identifiant_interne": f"{TAG}-INV-{suffix}",
        "entite_id": entite_id,
    }
    s, b = call("POST", "/assets", payload, cookie=cookie)
    assert s in (200, 201), (suffix, s, b)
    return b["id"]


def creer_ticket(cookie, titre, *, user_id=None, entite_id=None):
    payload = {"nature_code": "panne_materiel", "titre": titre}
    if user_id is not None:
        payload["user_id"] = user_id
    if entite_id is not None:
        payload["entite_id"] = entite_id
    s, b = call("POST", "/tickets", payload, cookie=cookie)
    assert s in (200, 201), (titre, s, b)
    return b["id"], b["reference"]


def creer_besoin(cookie, user_id):
    s, cats = call("GET", "/besoins/categories", cookie=cookie)
    cat_nom = None
    if s == 200 and cats:
        first = cats[0]
        cat_nom = first["nom"] if isinstance(first, dict) else str(first)
    if not cat_nom:
        with Session(engine) as sess:
            from app.models import BesoinCategorie
            row = sess.exec(select(BesoinCategorie).where(BesoinCategorie.actif.is_(True))).first()
            cat_nom = row.nom if row else "Ordinateur portable"
    s, b = call("POST", "/besoins", {"user_id": user_id, "type": cat_nom, "quantite": 1}, cookie=cookie)
    assert s in (200, 201), (user_id, cat_nom, s, b)
    return b["id"]


def creer_affectation_db(user_id, asset_id, entite_id):
    with Session(engine) as s:
        a = s.get(Asset, asset_id)
        a.statut = AssetStatus.affecte
        s.add(a)
        remise = Assignment(user_id=user_id, statut="en_cours", entite_id=entite_id)
        s.add(remise)
        s.flush()
        s.add(AssignmentAsset(assignment_id=remise.id, asset_id=asset_id))
        s.commit()
        return remise.id


def audit_entries(action=None, target=None):
    with Session(engine) as s:
        q = select(AuditLog)
        if action is not None:
            q = q.where(AuditLog.action == action)
        if target is not None:
            q = q.where(AuditLog.target == target)
        return s.exec(q.order_by(AuditLog.id.desc())).all()


def cleanup(created_refs):
    with Session(engine) as s:
        tok_ids = [t.id for t in s.exec(select(ApiToken).where(ApiToken.nom.like(f"{TAG}%"))).all()]
        if tok_ids:
            for c in s.exec(select(Confirmation).where(Confirmation.token_id.in_(tok_ids))).all():
                s.delete(c)
            for d in s.exec(select(ApiDelegation).where(ApiDelegation.token_id.in_(tok_ids))).all():
                s.delete(d)
            for sc in s.exec(select(ApiTokenScope).where(ApiTokenScope.token_id.in_(tok_ids))).all():
                s.delete(sc)
            s.flush()
            for t in s.exec(select(ApiToken).where(ApiToken.id.in_(tok_ids))).all():
                s.delete(t)
        # Pieces jointes et tickets de test
        tickets = s.exec(select(Ticket).where(
            (Ticket.titre.like(f"{TAG}%")) | (Ticket.reference.in_(created_refs["tickets"] or ["__none__"]))
        )).all()
        for t in tickets:
            for att in s.exec(select(Attachment).where(Attachment.entity_type == "ticket", Attachment.entity_id == t.id)).all():
                try:
                    filestore.delete_attachment(att.storage_ref)
                except Exception:
                    pass
                s.delete(att)
            sec = s.get(TicketSecurityDetail, t.id)
            if sec:
                s.delete(sec)
            for cm in s.exec(select(TicketComment).where(TicketComment.ticket_id == t.id)).all():
                s.delete(cm)
            s.flush()
            s.delete(t)
        # PurgeDocuments crees pendant le test
        for pd in s.exec(select(PurgeDocument).where(
            PurgeDocument.empreinte.in_(created_refs["sha256"] or ["__none__"])
        )).all():
            for ref in (pd.reference, pd.reference_quarantaine):
                if ref:
                    try:
                        filestore.delete_attachment(ref)
                    except Exception:
                        pass
            s.delete(pd)
        # Affectations, besoins, salaries, materiels
        u_ids = [u.id for u in s.exec(select(User).where(User.matricule.like(f"{TAG}%"))).all()]
        a_ids = [a.id for a in s.exec(select(Asset).where(Asset.identifiant_interne.like(f"{TAG}%"))).all()]
        if u_ids:
            for rem in s.exec(select(Assignment).where(Assignment.user_id.in_(u_ids))).all():
                for aa in s.exec(select(AssignmentAsset).where(AssignmentAsset.assignment_id == rem.id)).all():
                    s.delete(aa)
                s.flush()
                s.delete(rem)
            for b in s.exec(select(Besoin).where(Besoin.user_id.in_(u_ids))).all():
                s.delete(b)
            s.flush()
            for u in s.exec(select(User).where(User.id.in_(u_ids))).all():
                s.delete(u)
        if a_ids:
            for aa in s.exec(select(AssignmentAsset).where(AssignmentAsset.asset_id.in_(a_ids))).all():
                s.delete(aa)
            s.flush()
            for a in s.exec(select(Asset).where(Asset.id.in_(a_ids))).all():
                s.delete(a)
        for acc in s.exec(select(Account).where(Account.username.like(f"{TAG.lower()}%"))).all():
            for asc in s.exec(select(AccountScope).where(AccountScope.account_id == acc.id)).all():
                s.delete(asc)
            s.flush()
            s.delete(acc)
        s.flush()
        for e in s.exec(select(Entite).where(Entite.code.like(f"{TAG}%"))).all():
            s.delete(e)
        for al in s.exec(select(AuditLog).where(
            (AuditLog.actor.like(f"%{TAG}%")) | (AuditLog.actor.like(f"%{TAG.lower()}%"))
            | (AuditLog.target.in_(created_refs["audit_targets"] or ["__none__"]))
        )).all():
            s.delete(al)
        s.commit()


def main():
    created_refs = {"tickets": [], "sha256": [], "audit_targets": []}
    adm = login(ADMIN, ADMIN_PW)
    try:
        # ------------------------------------------------------------------ 1. Setup
        ent_a = creer_entite(adm, f"{TAG}-A", f"{TAG} Entite A")
        ent_b = creer_entite(adm, f"{TAG}-B", f"{TAG} Entite B")

        cook_it_a = creer_compte(adm, f"{TAG.lower()}_it_a", "informatique")
        cook_rh = creer_compte(adm, f"{TAG.lower()}_rh", "rh")
        cook_lec = creer_compte(adm, f"{TAG.lower()}_lec", "lecture")

        _, tok_outil = creer_jeton(adm, f"{TAG}_outil", f"{TAG.lower()}_out",
                                   ["assets_lecture", "users_lecture", "tickets_lecture"], assistant=False)
        id_it_all, tok_it_all = creer_jeton(
            adm, f"{TAG}_it_all", f"{TAG.lower()}_it", DROITS_1B, assistant=True, roles=["informatique"]
        )
        id_it_noright, tok_it_noright = creer_jeton(
            adm, f"{TAG}_it_noright", f"{TAG.lower()}_nr", ["assets_lecture"], assistant=True, roles=["informatique"]
        )
        id_it_a, tok_it_a = creer_jeton(
            adm, f"{TAG}_it_a", f"{TAG.lower()}_ita", DROITS_1B, assistant=True, roles=["informatique"], entites=[ent_a]
        )
        id_rh, tok_rh = creer_jeton(
            adm, f"{TAG}_rh", f"{TAG.lower()}_rh", DROITS_1B, assistant=True, roles=["rh"]
        )
        id_lec, tok_lec = creer_jeton(
            adm, f"{TAG}_lec", f"{TAG.lower()}_lec", list(DROITS_1B) + ["revues_lecture"],
            assistant=True, roles=["lecture"],
        )

        del_it_all = deleguer(adm, id_it_all)
        del_it_noright = deleguer(adm, id_it_noright)
        del_it_a = deleguer(cook_it_a, id_it_a)
        del_rh = deleguer(cook_rh, id_rh)
        del_lec = deleguer(cook_lec, id_lec)

        # Verifier GET /v1/me pour rh et lecture : aucun droit 1b effectif
        s, me_rh = call("GET", "/v1/me", bearer=tok_rh, delegation=del_rh)
        show("me_rh_sans_droits_1b", s == 200 and not (set(me_rh["droits"]) & set(DROITS_1B)), me_rh)
        s, me_lec = call("GET", "/v1/me", bearer=tok_lec, delegation=del_lec)
        show("me_lecture_sans_droits_1b", s == 200 and not (set(me_lec["droits"]) & set(DROITS_1B)), me_lec)
        s, me_it = call("GET", "/v1/me", bearer=tok_it_all, delegation=del_it_all)
        show("me_it_avec_droits_1b", s == 200 and set(DROITS_1B).issubset(set(me_it["droits"])), me_it)

        # Objets de base pour la matrice des droits
        u_mat = creer_salarie(adm, "MAT", ent_a)
        a_mat = creer_materiel(adm, "MAT", ent_a)
        t_mat_id, t_mat_ref = creer_ticket(adm, f"{TAG} Ticket matrice", entite_id=ent_a)
        created_refs["tickets"].append(t_mat_ref)
        s, pj_mat = upload_pj(t_mat_id, f"{TAG}_mat.png", make_png(), adm)
        assert s in (200, 201), (s, pj_mat)
        pj_mat_id = pj_mat["id"]

        routes = [
            ("DELETE", f"/v1/salaries/{u_mat}", None),
            ("POST", "/v1/salaries/suppression-lot", {"ids": [u_mat]}),
            ("DELETE", f"/v1/materiel/{a_mat}", None),
            ("POST", "/v1/materiel/suppression-lot", {"ids": [a_mat]}),
            ("POST", "/v1/materiel/reforme-lot", {"ids": [a_mat]}),
            ("DELETE", f"/v1/tickets/{t_mat_ref}/pieces-jointes/{pj_mat_id}", None),
        ]

        # ------------------------------------------------------------------ 2. Matrice droits & jetons
        outil_403 = all(call(m, p + "?dry_run=true", body, bearer=tok_outil)[0] == 403 for m, p, body in routes)
        show("jeton_outil_403_meme_dry_run", outil_403)

        sans_dry_403 = all(
            (lambda st, b: st == 403 and "confirmation_requise" in str(b))(
                *call(m, p, body, bearer=tok_it_all, delegation=del_it_all)
            )
            for m, p, body in routes
        )
        show("assistant_sans_dry_run_403", sans_dry_403)

        noright_403 = all(
            call(m, p + "?dry_run=true", body, bearer=tok_it_noright, delegation=del_it_noright)[0] == 403
            for m, p, body in routes
        )
        show("droit_manquant_403", noright_403)

        rh_403 = all(
            call(m, p + "?dry_run=true", body, bearer=tok_rh, delegation=del_rh)[0] == 403
            for m, p, body in routes
        )
        show("role_rh_403_toutes_routes", rh_403)

        lec_403 = all(
            call(m, p + "?dry_run=true", body, bearer=tok_lec, delegation=del_lec)[0] == 403
            for m, p, body in routes
        )
        show("role_lecture_403_toutes_routes", lec_403)

        # Lots vides -> 422
        empty_422 = all(
            call("POST", p + "?dry_run=true", {"ids": []}, bearer=tok_it_all, delegation=del_it_all)[0] == 422
            for p in ("/v1/salaries/suppression-lot", "/v1/materiel/suppression-lot", "/v1/materiel/reforme-lot")
        )
        show("lots_vides_422", empty_422)

        # ------------------------------------------------------------------ 3. Portee limitee & 404 uniforme
        u_b = creer_salarie(adm, "ENTB", ent_b)
        a_b = creer_materiel(adm, "ENTB", ent_b)
        t_b_id, t_b_ref = creer_ticket(adm, f"{TAG} Ticket B", entite_id=ent_b)
        created_refs["tickets"].append(t_b_ref)
        s, pj_b = upload_pj(t_b_id, f"{TAG}_b.png", make_png(), adm)
        assert s in (200, 201), (s, pj_b)
        pj_b_id = pj_b["id"]

        s1, b1 = call("DELETE", f"/v1/salaries/{u_b}?dry_run=true", bearer=tok_it_a, delegation=del_it_a)
        s2, b2 = call("DELETE", "/v1/salaries/99999999?dry_run=true", bearer=tok_it_a, delegation=del_it_a)
        show("scope_404_uniforme_salarie", s1 == 404 and s2 == 404 and b1 == b2, (s1, b1, s2, b2))

        s1, b1 = call("POST", "/v1/salaries/suppression-lot?dry_run=true", {"ids": [u_mat, u_b]},
                      bearer=tok_it_a, delegation=del_it_a)
        s2, b2 = call("POST", "/v1/salaries/suppression-lot?dry_run=true", {"ids": [u_mat, 99999999]},
                      bearer=tok_it_a, delegation=del_it_a)
        show("scope_404_uniforme_lot_salaries", s1 == 404 and s2 == 404 and b1 == b2, (s1, b1, s2, b2))

        s1, b1 = call("DELETE", f"/v1/materiel/{a_b}?dry_run=true", bearer=tok_it_a, delegation=del_it_a)
        s2, b2 = call("DELETE", "/v1/materiel/99999999?dry_run=true", bearer=tok_it_a, delegation=del_it_a)
        show("scope_404_uniforme_materiel", s1 == 404 and s2 == 404 and b1 == b2, (s1, b1, s2, b2))

        s1, b1 = call("POST", "/v1/materiel/suppression-lot?dry_run=true", {"ids": [a_mat, a_b]},
                      bearer=tok_it_a, delegation=del_it_a)
        s2, b2 = call("POST", "/v1/materiel/suppression-lot?dry_run=true", {"ids": [a_mat, 99999999]},
                      bearer=tok_it_a, delegation=del_it_a)
        show("scope_404_uniforme_lot_materiel", s1 == 404 and s2 == 404 and b1 == b2, (s1, b1, s2, b2))

        s1, b1 = call("POST", "/v1/materiel/reforme-lot?dry_run=true", {"ids": [a_mat, a_b]},
                      bearer=tok_it_a, delegation=del_it_a)
        s2, b2 = call("POST", "/v1/materiel/reforme-lot?dry_run=true", {"ids": [a_mat, 99999999]},
                      bearer=tok_it_a, delegation=del_it_a)
        show("scope_404_uniforme_lot_reforme", s1 == 404 and s2 == 404 and b1 == b2, (s1, b1, s2, b2))

        s1, b1 = call("DELETE", f"/v1/tickets/{t_b_ref}/pieces-jointes/{pj_b_id}?dry_run=true",
                      bearer=tok_it_a, delegation=del_it_a)
        s2, b2 = call("DELETE", "/v1/tickets/TKT-9999-99999/pieces-jointes/99999999?dry_run=true",
                      bearer=tok_it_a, delegation=del_it_a)
        show("scope_404_uniforme_pj", s1 == 404 and s2 == 404 and b1 == b2, (s1, b1, s2, b2))

        # Portee limitee autorisee dans son entite (ent_a)
        u_scope_ok = creer_salarie(adm, "SCOK", ent_a)
        s, sim = call("DELETE", f"/v1/salaries/{u_scope_ok}?dry_run=true", bearer=tok_it_a, delegation=del_it_a)
        ok_sim = s == 200 and sim.get("confirmation") is not None
        if ok_sim:
            sv, bv = valider_conf(cook_it_a, sim["confirmation"]["id"])
            with Session(engine) as sess:
                disparu = sess.get(User, u_scope_ok) is None
            show("portee_limitee_fonctionne_dans_son_entite", sv == 200 and disparu, (sv, bv))
        else:
            show("portee_limitee_fonctionne_dans_son_entite", False, (s, sim))

        # ------------------------------------------------------------------ 4. DELETE /v1/salaries/{user_id}
        u_hist = creer_salarie(adm, "HIST", ent_a)
        creer_besoin(adm, u_hist)
        s, b = call("DELETE", f"/v1/salaries/{u_hist}?dry_run=true", bearer=tok_it_all, delegation=del_it_all)
        show("salarie_unitaire_avec_historique_409", s == 409, (s, b))

        u_uni = creer_salarie(adm, "UNI", ent_a, nom=SECRET_NOM, prenom=SECRET_PRENOM)
        created_refs["audit_targets"].append(f"users/{u_uni}")
        t_u_id, t_u_ref = creer_ticket(adm, f"{TAG} Ticket salarie uni", user_id=u_uni, entite_id=ent_a)
        created_refs["tickets"].append(t_u_ref)
        s, pj_u = upload_pj(t_u_id, f"{TAG}_u.png", make_png((10, 20, 30)), adm)
        assert s in (200, 201), (s, pj_u)
        pj_u_sha = pj_u["sha256"]
        created_refs["sha256"].append(pj_u_sha)

        s, sim = call("DELETE", f"/v1/salaries/{u_uni}?dry_run=true", bearer=tok_it_all, delegation=del_it_all)
        conf_id = sim["confirmation"]["id"] if s == 200 and sim.get("confirmation") else None
        carte = lire_carte(adm, conf_id) if conf_id else {}
        dump_sim_carte = json.dumps(sim) + json.dumps(carte)
        minimise = (
            SECRET_NOM not in dump_sim_carte
            and SECRET_PRENOM not in dump_sim_carte
            and f"{TAG}MUNI" not in dump_sim_carte
            and "zz1b.exemple.test" not in dump_sim_carte
        )
        show("salarie_unitaire_simulation_minimisee",
             s == 200 and sim.get("resultat") == "supprime" and sim.get("tickets_a_purger") == 1 and minimise,
             (s, sim))

        # Aucun effet apres simulation
        with Session(engine) as sess:
            still_u = sess.get(User, u_uni) is not None
            still_pd = sess.exec(select(PurgeDocument).where(PurgeDocument.empreinte == pj_u_sha)).first() is None
        show("salarie_unitaire_simulation_sans_effet", still_u and still_pd)

        # Clic -> suppression effective + quarantaine PJ + trace + relecture + rejeu 409
        sv, bv = valider_conf(adm, conf_id)
        with Session(engine) as sess:
            gone_u = sess.get(User, u_uni) is None
            t_after = sess.get(Ticket, t_u_id)
            t_anon = t_after is not None and t_after.anonymise_le is not None
            pd = sess.exec(select(PurgeDocument).where(PurgeDocument.empreinte == pj_u_sha)).first()
            quarantaine_ok = pd is not None and pd.statut == "quarantaine" and bool(pd.reference_quarantaine)
        sr, br = call("GET", f"/v1/confirmations/{conf_id}", bearer=tok_it_all, delegation=del_it_all)
        traces = audit_entries("suppression", f"users/{u_uni}")
        trace_ok = any(tr.confirme_par == ADMIN and SECRET_NOM not in (tr.detail or "") for tr in traces)
        show("salarie_unitaire_clic_et_quarantaine",
             sv == 200 and gone_u and t_anon and quarantaine_ok
             and sr == 200 and br.get("effet") == "supprime" and trace_ok,
             (sv, gone_u, t_anon, quarantaine_ok, br, len(traces)))

        # Rejeu du clic -> 409
        s_rejeu, _ = call("POST", f"/confirmations/{conf_id}/valider", {"empreinte": carte["empreinte"]}, cookie=adm)
        show("confirmation_rejeu_clic_409", s_rejeu == 409, s_rejeu)

        # ------------------------------------------------------------------ 5. POST /v1/salaries/suppression-lot
        s, sim_inchange = call("POST", "/v1/salaries/suppression-lot?dry_run=true", {"ids": [u_hist]},
                               bearer=tok_it_all, delegation=del_it_all)
        show("salaries_lot_100pct_refuse_inchange",
             s == 200 and sim_inchange.get("resultat") == "inchange"
             and sim_inchange.get("a_supprimer") == 0 and len(sim_inchange.get("refuses") or []) == 1
             and "confirmation" not in sim_inchange,
             (s, sim_inchange))

        u_l1 = creer_salarie(adm, "LOT1", ent_a, nom=SECRET_NOM + "L1", prenom=SECRET_PRENOM + "L1")
        u_l2 = creer_salarie(adm, "LOT2", ent_a, nom=SECRET_NOM + "L2", prenom=SECRET_PRENOM + "L2")
        created_refs["audit_targets"].extend([f"users/{u_l1}", f"users/{u_l2}"])
        t_l1_id, t_l1_ref = creer_ticket(adm, f"{TAG} Ticket lot salarie", user_id=u_l1, entite_id=ent_a)
        created_refs["tickets"].append(t_l1_ref)
        s, pj_l1 = upload_pj(t_l1_id, f"{TAG}_l1.png", make_png((40, 50, 60)), adm)
        assert s in (200, 201), (s, pj_l1)
        created_refs["sha256"].append(pj_l1["sha256"])

        s, sim = call("POST", "/v1/salaries/suppression-lot?dry_run=true", {"ids": [u_l1, u_hist, u_l2]},
                      bearer=tok_it_all, delegation=del_it_all)
        conf_id = sim["confirmation"]["id"] if s == 200 and sim.get("confirmation") else None
        carte = lire_carte(adm, conf_id) if conf_id else {}
        dump = json.dumps(sim) + json.dumps(carte)
        show("salaries_lot_mixte_simulation_minimisee",
             s == 200 and sim.get("resultat") == "supprime" and sim.get("a_supprimer") == 2
             and len(sim.get("refuses") or []) == 1 and sim.get("tickets_a_purger") == 1
             and SECRET_NOM not in dump and SECRET_PRENOM not in dump
             and any(line.get("champ") == "elements.0" for line in (carte.get("recapitulatif") or [])),
             (s, sim))

        sv, _ = valider_conf(adm, conf_id)
        with Session(engine) as sess:
            l1_gone = sess.get(User, u_l1) is None
            l2_gone = sess.get(User, u_l2) is None
            hist_kept = sess.get(User, u_hist) is not None
            pd_l1 = sess.exec(select(PurgeDocument).where(PurgeDocument.empreinte == pj_l1["sha256"])).first()
            q_l1 = pd_l1 is not None and pd_l1.statut == "quarantaine"
        sr, br = call("GET", f"/v1/confirmations/{conf_id}", bearer=tok_it_all, delegation=del_it_all)
        tr_ok = bool(audit_entries("suppression", f"users/{u_l1}")) and bool(audit_entries("suppression", f"users/{u_l2}"))
        show("salaries_lot_clic_effectif",
             sv == 200 and l1_gone and l2_gone and hist_kept and q_l1 and sr == 200 and br.get("effet") == "supprime" and tr_ok,
             (sv, l1_gone, l2_gone, hist_kept, q_l1, br))

        # ------------------------------------------------------------------ 6. DELETE /v1/materiel/{asset_id}
        a_aff = creer_materiel(adm, "AFF", ent_a)
        creer_affectation_db(u_hist, a_aff, ent_a)
        s, b = call("DELETE", f"/v1/materiel/{a_aff}?dry_run=true", bearer=tok_it_all, delegation=del_it_all)
        show("materiel_unitaire_remis_409", s == 409, (s, b))

        a_uni = creer_materiel(adm, "UNI", ent_a)
        created_refs["audit_targets"].append(f"assets/{a_uni}")
        s, sim = call("DELETE", f"/v1/materiel/{a_uni}?dry_run=true", bearer=tok_it_all, delegation=del_it_all)
        conf_id = sim["confirmation"]["id"] if s == 200 and sim.get("confirmation") else None
        with Session(engine) as sess:
            still_a = sess.get(Asset, a_uni) is not None
        sv, _ = valider_conf(adm, conf_id)
        with Session(engine) as sess:
            gone_a = sess.get(Asset, a_uni) is None
        sr, br = call("GET", f"/v1/confirmations/{conf_id}", bearer=tok_it_all, delegation=del_it_all)
        tr_a = any(tr.confirme_par == ADMIN for tr in audit_entries("suppression", f"assets/{a_uni}"))
        show("materiel_unitaire_bout_en_bout",
             s == 200 and still_a and sv == 200 and gone_a and sr == 200 and br.get("effet") == "supprime" and tr_a,
             (s, sv, gone_a, br))

        # ------------------------------------------------------------------ 7. POST /v1/materiel/suppression-lot
        s, sim_in = call("POST", "/v1/materiel/suppression-lot?dry_run=true", {"ids": [a_aff]},
                         bearer=tok_it_all, delegation=del_it_all)
        show("materiel_lot_100pct_refuse_inchange",
             s == 200 and sim_in.get("resultat") == "inchange" and "confirmation" not in sim_in, (s, sim_in))

        a_l1 = creer_materiel(adm, "LOT1", ent_a)
        a_l2 = creer_materiel(adm, "LOT2", ent_a)
        created_refs["audit_targets"].extend([f"assets/{a_l1}", f"assets/{a_l2}"])
        s, sim = call("POST", "/v1/materiel/suppression-lot?dry_run=true", {"ids": [a_l1, a_aff, a_l2]},
                      bearer=tok_it_all, delegation=del_it_all)
        conf_id = sim["confirmation"]["id"] if s == 200 and sim.get("confirmation") else None
        sv, _ = valider_conf(adm, conf_id)
        with Session(engine) as sess:
            ok_db = sess.get(Asset, a_l1) is None and sess.get(Asset, a_l2) is None and sess.get(Asset, a_aff) is not None
        sr, br = call("GET", f"/v1/confirmations/{conf_id}", bearer=tok_it_all, delegation=del_it_all)
        show("materiel_lot_suppression_bout_en_bout",
             s == 200 and sim.get("a_supprimer") == 2 and len(sim.get("refuses") or []) == 1
             and sv == 200 and ok_db and sr == 200 and br.get("effet") == "supprime",
             (s, sv, ok_db, br))

        # ------------------------------------------------------------------ 8. POST /v1/materiel/reforme-lot
        a_ref_deja = creer_materiel(adm, "REFDEJA", ent_a)
        with Session(engine) as sess:
            obj = sess.get(Asset, a_ref_deja)
            obj.statut = AssetStatus.reforme
            sess.add(obj)
            sess.commit()

        s, sim_in = call("POST", "/v1/materiel/reforme-lot?dry_run=true", {"ids": [a_aff, a_ref_deja]},
                         bearer=tok_it_all, delegation=del_it_all)
        show("materiel_reforme_lot_100pct_refuse_inchange",
             s == 200 and sim_in.get("resultat") == "inchange" and len(sim_in.get("refuses") or []) == 2
             and "confirmation" not in sim_in,
             (s, sim_in))

        a_r1 = creer_materiel(adm, "REF1", ent_a)
        a_r2 = creer_materiel(adm, "REF2", ent_a)
        created_refs["audit_targets"].extend([f"assets/{a_r1}", f"assets/{a_r2}"])
        s, sim = call("POST", "/v1/materiel/reforme-lot?dry_run=true", {"ids": [a_r1, a_aff, a_r2, a_ref_deja]},
                      bearer=tok_it_all, delegation=del_it_all)
        conf_id = sim["confirmation"]["id"] if s == 200 and sim.get("confirmation") else None
        with Session(engine) as sess:
            before_stock = sess.get(Asset, a_r1).statut == AssetStatus.stock
        sv, _ = valider_conf(adm, conf_id)
        with Session(engine) as sess:
            r1_ok = sess.get(Asset, a_r1).statut == AssetStatus.reforme
            r2_ok = sess.get(Asset, a_r2).statut == AssetStatus.reforme
            aff_ok = sess.get(Asset, a_aff).statut == AssetStatus.affecte
        sr, br = call("GET", f"/v1/confirmations/{conf_id}", bearer=tok_it_all, delegation=del_it_all)
        tr_r1 = any(tr.confirme_par == ADMIN for tr in audit_entries("modification", f"assets/{a_r1}"))
        show("materiel_reforme_lot_bout_en_bout",
             s == 200 and sim.get("resultat") == "modifie" and sim.get("a_reformer") == 2
             and len(sim.get("refuses") or []) == 2 and before_stock
             and sv == 200 and r1_ok and r2_ok and aff_ok
             and sr == 200 and br.get("effet") == "modifie" and tr_r1,
             (s, sv, r1_ok, r2_ok, aff_ok, br))

        # ------------------------------------------------------------------ 9. DELETE /v1/tickets/{ref}/pieces-jointes/{pj_id}
        # Ticket sensible (signale) -> 404 uniforme identique a une PJ inexistante
        t_sens_id, t_sens_ref = creer_ticket(adm, f"{TAG} Ticket sensible", entite_id=ent_a)
        created_refs["tickets"].append(t_sens_ref)
        s, pj_sens = upload_pj(t_sens_id, f"{TAG}_sens.png", make_png((90, 10, 10)), adm)
        assert s in (200, 201), (s, pj_sens)
        with Session(engine) as sess:
            ts = sess.get(Ticket, t_sens_id)
            ts.niveau_securite = "signale"
            sess.add(ts)
            sess.commit()
        s1, b1 = call("DELETE", f"/v1/tickets/{t_sens_ref}/pieces-jointes/{pj_sens['id']}?dry_run=true",
                      bearer=tok_it_all, delegation=del_it_all)
        s2, b2 = call("DELETE", f"/v1/tickets/{t_mat_ref}/pieces-jointes/99999999?dry_run=true",
                      bearer=tok_it_all, delegation=del_it_all)
        show("pj_ticket_sensible_404_uniforme", s1 == 404 and s2 == 404 and b1 == b2, (s1, b1, s2, b2))

        # Ticket ferme -> 409
        t_ferme_id, t_ferme_ref = creer_ticket(adm, f"{TAG} Ticket ferme", entite_id=ent_a)
        created_refs["tickets"].append(t_ferme_ref)
        s, pj_ferme = upload_pj(t_ferme_id, f"{TAG}_ferme.png", make_png((70, 70, 70)), adm)
        assert s in (200, 201), (s, pj_ferme)
        with Session(engine) as sess:
            tf = sess.get(Ticket, t_ferme_id)
            tf.statut = "ferme"
            sess.add(tf)
            sess.commit()
        s, b = call("DELETE", f"/v1/tickets/{t_ferme_ref}/pieces-jointes/{pj_ferme['id']}?dry_run=true",
                    bearer=tok_it_all, delegation=del_it_all)
        show("pj_ticket_ferme_409", s == 409, (s, b))

        # Ticket ouvert normal : minimisation display_name + fichier intact apres sim + supprime apres clic
        t_pj_id, t_pj_ref = creer_ticket(adm, f"{TAG} Ticket PJ ok", entite_id=ent_a)
        created_refs["tickets"].append(t_pj_ref)
        created_refs["audit_targets"].append(t_pj_ref)
        s, pj_ok = upload_pj(t_pj_id, SECRET_FILENAME, make_png((20, 150, 200)), adm)
        assert s in (200, 201), (s, pj_ok)
        pj_ok_id = pj_ok["id"]
        with Session(engine) as sess:
            att_before = sess.get(Attachment, pj_ok_id)
            storage_ref_ok = att_before.storage_ref

        s, sim = call("DELETE", f"/v1/tickets/{t_pj_ref}/pieces-jointes/{pj_ok_id}?dry_run=true",
                      bearer=tok_it_all, delegation=del_it_all)
        conf_id = sim["confirmation"]["id"] if s == 200 and sim.get("confirmation") else None
        carte = lire_carte(adm, conf_id) if conf_id else {}
        dump = json.dumps(sim) + json.dumps(carte)
        dl_st_sim, _ = download_pj(t_pj_id, pj_ok_id, adm)
        show("pj_simulation_minimisee_et_fichier_intact",
             s == 200 and sim.get("resultat") == "supprime"
             and SECRET_FILENAME not in dump and "FactureConfidentielle" not in dump
             and dl_st_sim == 200,
             (s, dl_st_sim, sim))

        sv, _ = valider_conf(adm, conf_id)
        dl_st_after, _ = download_pj(t_pj_id, pj_ok_id, adm)
        with Session(engine) as sess:
            att_gone = sess.get(Attachment, pj_ok_id) is None
        fichier_efface = False
        try:
            filestore.read_attachment(storage_ref_ok)
        except Exception:
            fichier_efface = True
        sr, br = call("GET", f"/v1/confirmations/{conf_id}", bearer=tok_it_all, delegation=del_it_all)
        traces_pj = audit_entries("pj_suppression", t_pj_ref)
        tr_pj_ok = any(tr.confirme_par == ADMIN and SECRET_FILENAME not in (tr.detail or "") for tr in traces_pj)
        show("pj_clic_supprime_base_et_disque",
             sv == 200 and att_gone and dl_st_after == 404 and fichier_efface
             and sr == 200 and br.get("effet") == "supprime" and tr_pj_ok,
             (sv, att_gone, dl_st_after, fichier_efface, br, len(traces_pj)))

        # ------------------------------------------------------------------ 10. Concurrence (TOCTOU) & retrait de perimetre
        # 10a. Salarie unitaire modifie (ajout besoin) entre sim et clic -> 409, salarie intact, 0 trace metier
        u_toc = creer_salarie(adm, "TOC1", ent_a)
        created_refs["audit_targets"].append(f"users/{u_toc}")
        s, sim = call("DELETE", f"/v1/salaries/{u_toc}?dry_run=true", bearer=tok_it_all, delegation=del_it_all)
        conf_id = sim["confirmation"]["id"]
        creer_besoin(adm, u_toc)
        sv, bv = valider_conf(adm, conf_id)
        with Session(engine) as sess:
            still_toc = sess.get(User, u_toc) is not None
        no_trace = not audit_entries("suppression", f"users/{u_toc}")
        show("toctou_salarie_409_sans_ecriture_ni_trace", sv == 409 and still_toc and no_trace, (sv, bv, still_toc, no_trace))

        # 10b. Lot reforme modifie (statut change avant clic) -> 409, aucun autre materiel reforme, 0 trace
        a_t1 = creer_materiel(adm, "TOC1", ent_a)
        a_t2 = creer_materiel(adm, "TOC2", ent_a)
        created_refs["audit_targets"].extend([f"assets/{a_t1}", f"assets/{a_t2}"])
        s, sim = call("POST", "/v1/materiel/reforme-lot?dry_run=true", {"ids": [a_t1, a_t2]},
                      bearer=tok_it_all, delegation=del_it_all)
        conf_id = sim["confirmation"]["id"]
        with Session(engine) as sess:
            obj = sess.get(Asset, a_t1)
            obj.statut = AssetStatus.reforme
            sess.add(obj)
            sess.commit()
        sv, bv = valider_conf(adm, conf_id)
        with Session(engine) as sess:
            t2_still_stock = sess.get(Asset, a_t2).statut == AssetStatus.stock
        no_trace_r = not audit_entries("modification", f"assets/{a_t2}")
        show("toctou_reforme_lot_409_sans_ecriture_ni_trace",
             sv == 409 and t2_still_stock and no_trace_r, (sv, bv, t2_still_stock, no_trace_r))

        # 10c. PJ ticket ferme entre sim et clic -> 409, fichier toujours telechargeable, 0 trace pj_suppression
        t_toc_id, t_toc_ref = creer_ticket(adm, f"{TAG} Ticket PJ TOCTOU", entite_id=ent_a)
        created_refs["tickets"].append(t_toc_ref)
        created_refs["audit_targets"].append(t_toc_ref)
        s, pj_toc = upload_pj(t_toc_id, f"{TAG}_toc.png", make_png((110, 120, 130)), adm)
        assert s in (200, 201), (s, pj_toc)
        s, sim = call("DELETE", f"/v1/tickets/{t_toc_ref}/pieces-jointes/{pj_toc['id']}?dry_run=true",
                      bearer=tok_it_all, delegation=del_it_all)
        conf_id = sim["confirmation"]["id"]
        with Session(engine) as sess:
            tt = sess.get(Ticket, t_toc_id)
            tt.statut = "ferme"
            sess.add(tt)
            sess.commit()
        sv, bv = valider_conf(adm, conf_id)
        dl_st_toc, _ = download_pj(t_toc_id, pj_toc["id"], adm)
        no_trace_pj = not audit_entries("pj_suppression", t_toc_ref)
        show("toctou_pj_409_fichier_intact_et_0_trace",
             sv == 409 and dl_st_toc == 200 and no_trace_pj, (sv, bv, dl_st_toc, no_trace_pj))

        # 10d. Retrait de perimetre avant le clic -> 404 perimetre_retire, materiel intact
        a_ret = creer_materiel(adm, "RETPERIM", ent_a)
        created_refs["audit_targets"].append(f"assets/{a_ret}")
        s, sim = call("DELETE", f"/v1/materiel/{a_ret}?dry_run=true", bearer=tok_it_a, delegation=del_it_a)
        conf_id = sim["confirmation"]["id"]
        with Session(engine) as sess:
            obj = sess.get(Asset, a_ret)
            obj.entite_id = ent_b
            sess.add(obj)
            sess.commit()
        sv, bv = valider_conf(cook_it_a, conf_id)
        with Session(engine) as sess:
            still_ret = sess.get(Asset, a_ret) is not None
        show("perimetre_retire_au_clic_404", sv == 404 and still_ret, (sv, bv, still_ret))

    finally:
        cleanup(created_refs)

    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
