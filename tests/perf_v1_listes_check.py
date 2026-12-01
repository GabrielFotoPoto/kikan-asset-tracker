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

"""Controle HTTP et PostgreSQL de la pagination SQL et des agregats SQL sur volume synthetique (PR perf /v1)."""
from collections import Counter
from contextlib import contextmanager
from datetime import date, timedelta
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request

from sqlalchemy import delete, event
from sqlmodel import Session, select

from app import attachments as att_svc, filestore
from app.db import engine
from app.models import (Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, Application, Assignment,
                        Attachment, Entite, PurgeDocument, Signature, User, UserApplication)
from app.routers import storage_admin

BASE = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
MARQUEUR = "ZZPF" + secrets.token_hex(4).upper()
VOL_ACCES = 2400
VOL_DOCS = 2400
VOL_SIGS = 2400
VOL_PJ = 1200
echecs = 0


def verifier(libelle, condition):
    global echecs
    echecs += not condition
    print(("PASS " if condition else "FAIL ") + libelle)


def appel(methode, chemin, corps=None, *, cookie=None, jeton=None):
    headers = {"Content-Type": "application/json"}
    if cookie:
        headers.update({"Cookie": "kikan_session=" + cookie, "X-Kikan-Request": "1"})
    if jeton:
        headers["Authorization"] = "Bearer " + jeton
    data = json.dumps(corps).encode() if corps is not None else None
    req = urllib.request.Request(BASE + chemin, data=data, method=methode, headers=headers)
    try:
        rep = urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as err:
        rep = err
    with rep:
        brut = rep.read()
        if rep.headers.get_content_type() == "application/json":
            return rep.status, json.loads(brut)
        return rep.status, brut.decode("utf-8", errors="replace")


def connexion(nom, mot_de_passe):
    statut, corps = appel("POST", "/auth/login", {"username": nom, "password": mot_de_passe})
    assert statut == 200, f"Connexion refusee ({statut})"
    return corps["access_token"]


@contextmanager
def capturer_sql():
    requetes = []

    def avant(_conn, _cursor, statement, _params, _ctx, _many):
        requetes.append(" ".join(statement.split()))

    event.listen(engine, "before_cursor_execute", avant)
    try:
        yield requetes
    finally:
        event.remove(engine, "before_cursor_execute", avant)


def preparer_donnees():
    with Session(engine) as session:
        ent = Entite(code=MARQUEUR, nom=MARQUEUR + " Entite")
        app = Application(nom=MARQUEUR + " App")
        session.add_all([ent, app])
        session.flush()

        # Homonymes volontaires pour tester le tie-breaker SQL sur UserApplication.id.
        users = [
            User(nom=MARQUEUR + f"_{i % 60:02d}", prenom="Homonyme" if i < 20 else f"Prenom{i:04d}",
                 matricule=f"{MARQUEUR}{i:05d}", entite_id=ent.id, service="IT")
            for i in range(VOL_ACCES)
        ]
        session.add_all(users)
        session.flush()

        session.add_all([
            UserApplication(user_id=u.id, application_id=app.id, acces=(i % 2 == 0),
                            note="secret_libre", attribue_par="admin_test")
            for i, u in enumerate(users)
        ])

        base_date = date(2024, 1, 1)
        session.add_all([
            PurgeDocument(
                reference=f"local:tests/{MARQUEUR}_{i:05d}.pdf",
                moteur="local" if i % 3 else "sharepoint",
                statut="quarantaine" if i % 3 else "ged_a_supprimer",
                empreinte=f"{i:064x}",
                echeance=base_date + timedelta(days=i // 10),
            )
            for i in range(VOL_DOCS)
        ])

        asg = Assignment(user_id=users[0].id, cree_par=MARQUEUR)
        session.add(asg)
        session.flush()

        # Repartition incluant refs valides (5 moteurs), ancien format /archive/..., prefixes locaux et cas illisibles PostgreSQL.
        cas_particuliers = [
            None,
            "",
            "local:chartes/test_charte.pdf",
            "local:pieces-jointes/test_pj.pdf",
            filestore.LOCAL_ROOT.rstrip("/") + "/2026/legacy_sig.pdf",
            "smb:2026/sig_smb.pdf",
            "webdav:2026/sig_wd.pdf",
            "sharepoint:2026/sig_sp.pdf",
            "docuware:2026/sig_dw.pdf",
            "local:../traverse.pdf",
            "local:./dot.pdf",
            "local:a/.",
            "local:a//b.pdf",
            "local:accent_\xe9.pdf",
            "inconnu:2026/x.pdf",
            "local:2026/fin_de_ligne.pdf\n",
            "local:2026/milieu\nde_ligne.pdf",
            "SMB:2026/majuscules.pdf",
            "Local:2026/majuscules.pdf",
            "smb:",
            filestore.LOCAL_ROOT.rstrip("/") + "/",
            "local:a/foo..bar.pdf",
            "local:dir/",
        ]
        sigs = []
        for i in range(VOL_SIGS):
            if i < len(cas_particuliers):
                ref = cas_particuliers[i]
            else:
                moteur = ("local", "smb", "webdav", "sharepoint", "docuware")[i % 5]
                ref = f"{moteur}:2026/{MARQUEUR}_{i:05d}.pdf"
            sigs.append(Signature(assignment_id=asg.id, ged_reference=ref))
        session.add_all(sigs)

        pjs = []
        for i in range(VOL_PJ):
            if i == 0:
                ref = ""
            elif i == 1:
                ref = "local:../hors.pdf"
            elif i == 2:
                ref = filestore.LOCAL_ROOT.rstrip("/") + "/pieces-jointes/old.pdf"
            else:
                moteur = ("local", "smb", "webdav")[i % 3]
                ref = f"{moteur}:pieces-jointes/{MARQUEUR}/{i:05d}.pdf"
            pjs.append(Attachment(
                entity_type="ticket",
                entity_id=1,
                storage_ref=ref,
                sha256=f"{i:064x}",
                mime_type="application/pdf",
                size_bytes=100 + (i % 50),
                display_name=f"{MARQUEUR}_{i}.pdf",
            ))
        session.add_all(pjs)
        session.commit()
        return {"entite_id": ent.id, "application_id": app.id, "assignment_id": asg.id}


def nettoyer(ids):
    with Session(engine) as session:
        tokens = select(ApiToken.id).where(ApiToken.nom.startswith(MARQUEUR))
        comptes = select(Account.id).where(Account.username.startswith("test_" + MARQUEUR.lower()))
        salaries = select(User.id).where(User.matricule.startswith(MARQUEUR))
        asgs = select(Assignment.id).where(Assignment.cree_par == MARQUEUR)
        for req in (
            delete(ApiDelegation).where(ApiDelegation.token_id.in_(tokens)),
            delete(ApiTokenScope).where(ApiTokenScope.token_id.in_(tokens)),
            delete(ApiToken).where(ApiToken.id.in_(tokens)),
            delete(AccountScope).where(AccountScope.account_id.in_(comptes)),
            delete(Account).where(Account.id.in_(comptes)),
            delete(Signature).where(Signature.assignment_id.in_(asgs)),
            delete(Assignment).where(Assignment.id.in_(asgs)),
            delete(Attachment).where(Attachment.display_name.startswith(MARQUEUR)),
            delete(PurgeDocument).where(PurgeDocument.reference.contains(MARQUEUR)),
            delete(UserApplication).where(UserApplication.user_id.in_(salaries)),
            delete(User).where(User.id.in_(salaries)),
            delete(Application).where(Application.nom.startswith(MARQUEUR)),
            delete(Entite).where(Entite.code == MARQUEUR),
        ):
            session.execute(req)
        session.commit()


def reference_python(session):
    """Ancien calcul de storage_admin.status, ligne par ligne (filestore.parse_reference, is_pending, ...)."""
    sigs, pend, illisibles = Counter(), 0, 0
    for sig in session.exec(select(Signature)).all():
        if not sig.ged_reference:
            continue
        try:
            sigs[filestore.parse_reference(sig.ged_reference)[0]] += 1
        except filestore.StorageError:
            illisibles += 1
        if filestore.is_pending(sig.ged_reference):
            pend += 1
    pj, pj_pend, pj_total = Counter(), 0, 0
    for att in session.exec(select(Attachment)).all():
        pj_total += 1
        try:
            pj[filestore.parse_reference(att.storage_ref)[0]] += 1
        except filestore.StorageError:
            pass
        if filestore.is_attachment_pending(att.storage_ref):
            pj_pend += 1
    return ({"par_backend": dict(sigs), "en_attente_de_depot": pend, "references_illisibles": illisibles},
            dict(pj), pj_total, pj_pend)


def verifier_parite_moteurs_distants():
    """Parite SQL PostgreSQL / Python avec un moteur actif distant (smb, sharepoint, docuware) et un moteur de pieces
    jointes distant ou local : seul le processus de ce controle change de reglage, jamais l'API."""
    ancien_actif, ancien_pj = filestore.ACTIVE, os.environ.get("KIKAN_ATTACHMENTS_BACKEND")
    try:
        for actif, pj in (("smb", "inherit"), ("sharepoint", "local"), ("docuware", "webdav")):
            filestore.ACTIVE = actif
            os.environ["KIKAN_ATTACHMENTS_BACKEND"] = pj
            with Session(engine) as session:
                documents, pj_par, pj_total, pj_pend = reference_python(session)
                etat = storage_admin.status(session)
            verifier(f"parite PostgreSQL avec le moteur {actif} (pieces jointes : {pj}) : documents en attente, illisibles, "
                     f"pieces jointes en attente ({documents['en_attente_de_depot']}, {documents['references_illisibles']}, "
                     f"{pj_pend})",
                     etat["documents"] == documents and etat["pieces_jointes"]["par_backend"] == pj_par
                     and etat["pieces_jointes"]["total"] == pj_total and etat["pieces_jointes"]["en_attente_de_depot"] == pj_pend
                     and documents["en_attente_de_depot"] > 0)
    finally:
        filestore.ACTIVE = ancien_actif
        if ancien_pj is None:
            os.environ.pop("KIKAN_ATTACHMENTS_BACKEND", None)
        else:
            os.environ["KIKAN_ATTACHMENTS_BACKEND"] = ancien_pj


def main():
    ids = None
    try:
        ids = preparer_donnees()
        admin = connexion(os.environ.get("TEST_ADMIN_USER", "admin"), os.environ["TEST_ADMIN_PASSWORD"])
        statut, jeton_info = appel("POST", "/integrations/tokens", {
            "nom": MARQUEUR + " global",
            "droits": ["revues_acces_lecture", "rgpd_lecture", "exploitation_lecture"],
            "usage": "outil",
            "portee_globale": True,
            "jours": 1,
        }, cookie=admin)
        assert statut == 201, f"Jeton refuse ({statut})"
        jeton = jeton_info["jeton"]

        # 1. /v1/revues/acces : pagination SQL, completude sans doublon ni trou, et compatibilite ecran + CSV.
        t0 = time.monotonic()
        st, defaut = appel("GET", f"/v1/revues/acces?application_id={ids['application_id']}", jeton=jeton)
        duree_acces = time.monotonic() - t0
        verifier(f"/v1/revues/acces defaut : 200 lignes sur {VOL_ACCES} ({duree_acces:.3f}s)",
                 st == 200 and defaut["count"] == VOL_ACCES and len(defaut["rows"]) == 200)

        matricules_pagines = []
        for off in range(0, VOL_ACCES, 1000):
            s_p, page = appel("GET", f"/v1/revues/acces?application_id={ids['application_id']}&limit=1000&offset={off}", jeton=jeton)
            assert s_p == 200 and page["count"] == VOL_ACCES
            matricules_pagines.extend(r["matricule"] for r in page["rows"])
        verifier("/v1/revues/acces : pagination complete sans doublon ni omission (2400 lignes)",
                 len(matricules_pagines) == VOL_ACCES and len(set(matricules_pagines)) == VOL_ACCES)

        st_ui, ui_acces = appel("GET", f"/revues/acces?application_id={ids['application_id']}", cookie=admin)
        st_csv, csv_acces = appel("GET", f"/revues/acces?application_id={ids['application_id']}&format=csv", cookie=admin)
        verifier("compatibilite ecran /revues/acces (liste complete JSON + export CSV)",
                 st_ui == 200 and ui_acces["count"] == VOL_ACCES and len(ui_acces["rows"]) == VOL_ACCES
                 and st_csv == 200 and len(csv_acces.splitlines()) == VOL_ACCES + 1)

        # 2. /v1/rgpd/documents : pagination SQL sans lecture complete, ordre stable, et compatibilite ecran.
        t0 = time.monotonic()
        st, docs_defaut = appel("GET", "/v1/rgpd/documents", jeton=jeton)
        duree_docs = time.monotonic() - t0
        verifier(f"/v1/rgpd/documents defaut : 200 docs sur total >= {VOL_DOCS} ({duree_docs:.3f}s)",
                 st == 200 and docs_defaut["total"] >= VOL_DOCS and len(docs_defaut["documents"]) == 200)

        ids_pagines = []
        off = 0
        total_docs = None
        while total_docs is None or off < total_docs:
            s_d, page_d = appel("GET", f"/v1/rgpd/documents?limit=1000&offset={off}", jeton=jeton)
            assert s_d == 200
            total_docs = page_d["total"]
            if not page_d["documents"]:
                break
            ids_pagines.extend(d["id"] for d in page_d["documents"])
            off += len(page_d["documents"])

        st_ui_d, ui_docs = appel("GET", "/rgpd/documents", cookie=admin)
        verifier("/v1/rgpd/documents : pagination SQL exacte et ecran inchange",
                 len(ids_pagines) == total_docs and len(set(ids_pagines)) == total_docs
                 and st_ui_d == 200 and set(ui_docs) == {"aujourdhui", "documents"}
                 and [d["id"] for d in ui_docs["documents"]] == ids_pagines)

        # 3. /v1/stockage/etat et PostgreSQL : parite stricte avec filestore.parse_reference / is_pending + agregat rapide.
        with Session(engine) as session:
            py_sigs = Counter()
            py_pend = 0
            py_unread = 0
            for sig in session.exec(select(Signature)).all():
                if not sig.ged_reference:
                    continue
                try:
                    py_sigs[filestore.parse_reference(sig.ged_reference)[0]] += 1
                except filestore.StorageError:
                    py_unread += 1
                if filestore.is_pending(sig.ged_reference):
                    py_pend += 1
            py_pj = Counter()
            py_pj_pend = 0
            py_pj_total = 0
            for att in session.exec(select(Attachment)).all():
                py_pj_total += 1
                try:
                    py_pj[filestore.parse_reference(att.storage_ref)[0]] += 1
                except filestore.StorageError:
                    pass
                if filestore.is_attachment_pending(att.storage_ref):
                    py_pj_pend += 1
            py_pj_vol = att_svc.volume_total_octets(session)

            with capturer_sql() as sqls:
                sql_etat = storage_admin.status(session)

        t0 = time.monotonic()
        st_stk, api_stk = appel("GET", "/v1/stockage/etat", jeton=jeton)
        duree_stk = time.monotonic() - t0
        verifier(f"/v1/stockage/etat : parite SQL/PostgreSQL sur >= {VOL_SIGS} signatures et {VOL_PJ} PJ ({duree_stk:.3f}s)",
                 st_stk == 200
                 and sql_etat["documents"] == {"par_backend": dict(py_sigs), "en_attente_de_depot": py_pend,
                                               "references_illisibles": py_unread}
                 and sql_etat["pieces_jointes"]["par_backend"] == dict(py_pj)
                 and sql_etat["pieces_jointes"]["total"] == py_pj_total
                 and sql_etat["pieces_jointes"]["en_attente_de_depot"] == py_pj_pend
                 and sql_etat["pieces_jointes"]["volume_octets"] == py_pj_vol
                 and api_stk["documents"] == sql_etat["documents"]
                 and api_stk["pieces_jointes"]["total"] == py_pj_total
                 and api_stk["pieces_jointes"]["volume_octets"] == py_pj_vol
                 and any("GROUP BY" in q for q in sqls)
                 and not any(q.startswith("SELECT signatures.id") or q.startswith("SELECT attachments.id") for q in sqls))
        verifier_parite_moteurs_distants()
    finally:
        if ids is not None:
            nettoyer(ids)
    print(f"ECHECS: {echecs}")
    return int(bool(echecs))


if __name__ == "__main__":
    sys.exit(main())
