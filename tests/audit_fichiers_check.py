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

"""Audit S5 : fichiers effaces ou deplaces, purge RGPD et charte active sur vraie API et vrai PostgreSQL.

Verifie :
- Criteres 1 a 3 : charte active gardee apres un COMMIT reussi suivi d'une coupure (clic et ecran), effacee si le commit
  echoue vraiment alors que la base repond (simulation de coupure en memoire dans ce processus).
- Critere 4 : journal bloque + POST /rgpd/quarantaine/supprimer -> 503, aucun fichier efface, ligne inchangee.
- Critere 5 : journal bloque entre l'effacement et la trace -> resultat en file, ligne supprimee, aucune erreur.
- Critere 6 : journal bloque + POST /rgpd/purge -> 503, aucun salarie supprime, aucun fichier deplace.
- Critere 9 : compte rh + POST /rgpd/quarantaine/supprimer -> 403, fichiers intacts, aucune trace d'intention.
- Complements S5 : deplacer_en_attente ne leve jamais journal bloque, restaurer/confirmer_ged/purger_chartes_orphelines
  refusent en 503 journal bloque sans effet de bord.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... <prefixe>-api python - < tests/audit_fichiers_check.py
"""
import contextlib
import hashlib
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from io import BytesIO

sys.path.insert(0, "/app")
from fastapi import HTTPException, UploadFile  # noqa: E402
from sqlalchemy import func, text  # noqa: E402
from sqlalchemy.exc import OperationalError  # noqa: E402
from sqlmodel import Session, col, delete, select  # noqa: E402

from app import confirmations, filestore, purge, reminders  # noqa: E402
from app.audit import JournalOccupe  # noqa: E402
from app.audit_chaine import VERROU_CHAINE  # noqa: E402
from app.auth import hash_password  # noqa: E402
from app.db import engine  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.models import (Account, Assignment, AuditAttente, AuditLog, EmployeeStatus,  # noqa: E402
                        Policy, PurgeDocument, Role, Signature, User)
from app.routers import policies as policies_router  # noqa: E402
from app.scope import GLOBAL  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
X = secrets.token_hex(3)
RH_USER = f"zzrh_{X}"
RH_PW = "ZzTest!Pass#" + secrets.token_hex(6)
MARQUEUR = f"ZZS5_{X}"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:300] if detail != "" else ""), flush=True)


def j(method, path, body=None, token=None):
    entetes = {"Content-Type": "application/json"} | ({"Authorization": "Bearer " + token} if token else {})
    req = urllib.request.Request(
        B + path,
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers=entetes,
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"null")
    except TimeoutError:
        return 0, None
    except urllib.error.HTTPError as e:
        brut = e.read()
        try:
            return e.code, json.loads(brut)
        except ValueError:
            return e.code, brut


def login(username, password):
    s, r = j("POST", "/auth/login", {"username": username, "password": password})
    assert s == 200, f"Connexion refusee pour {username}: {s} {r}"
    return r["access_token"]


def dernier(modele):
    with Session(engine) as s:
        return s.exec(select(func.max(modele.id))).one() or 0


def en_file():
    with Session(engine) as s:
        return s.exec(select(AuditAttente.id)).first() is not None


def attendre(condition, secondes=30):
    fin = time.monotonic() + secondes
    while time.monotonic() < fin:
        if condition():
            return True
        time.sleep(0.5)
    return False


def calme():
    time.sleep(6)
    attendre(lambda: not en_file())


@contextlib.contextmanager
def planificateur_en_pause():
    """Tient le verrou consultatif de `reminders.single_runner` pour empecher la boucle de fond de l'API d'intervenir."""
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as verrou:
        verrou.execute(text("SELECT pg_advisory_lock(:k)"), {"k": reminders.LOCK_KEY})
        try:
            yield verrou
        finally:
            verrou.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": reminders.LOCK_KEY})


@contextlib.contextmanager
def journal_bloque():
    with engine.connect() as verrou:
        verrou.execute(text("SELECT pg_advisory_lock(:c)"), {"c": VERROU_CHAINE})
        try:
            yield
        finally:
            verrou.execute(text("SELECT pg_advisory_unlock(:c)"), {"c": VERROU_CHAINE})


def existe_local(ref):
    _, key = filestore.parse_reference(ref)
    return os.path.exists(filestore.get_backend("local")._path(key))


def ecrire_local(key, data=b"%PDF-1.4\nzz-test"):
    filestore.get_backend("local").write(key, data)
    return filestore.make_reference("local", key)


def supprimer_local(ref):
    if ref:
        try:
            filestore.delete_document(ref)
        except Exception:  # noqa: BLE001
            pass


def traces_depuis(depuis, actions):
    with Session(engine) as s:
        return list(s.exec(select(AuditLog).where(AuditLog.id > depuis, col(AuditLog.action).in_(actions)).order_by(col(AuditLog.id))))


def traces_file_depuis(depuis, actions):
    with Session(engine) as s:
        return list(s.exec(select(AuditAttente).where(AuditAttente.id > depuis, col(AuditAttente.action).in_(actions)).order_by(col(AuditAttente.id))))


def nettoyer(refs, policy_ids, user_ids, purge_ids):
    for ref in refs:
        supprimer_local(ref)
    with Session(engine) as s:
        if purge_ids:
            s.execute(delete(PurgeDocument).where(col(PurgeDocument.id).in_(purge_ids)))
        if policy_ids:
            s.execute(delete(Policy).where(col(Policy.id).in_(policy_ids)))
        if user_ids:
            asg_ids = list(s.exec(select(Assignment.id).where(col(Assignment.user_id).in_(user_ids))).all())
            if asg_ids:
                s.execute(delete(Signature).where(col(Signature.assignment_id).in_(asg_ids)))
                s.execute(delete(Assignment).where(col(Assignment.id).in_(asg_ids)))
            s.execute(delete(User).where(col(User.id).in_(user_ids)))
        s.execute(delete(Account).where(Account.username == RH_USER))
        s.commit()


def main():
    refs_a_nettoyer = []
    policy_ids = []
    user_ids = []
    purge_ids = []

    adm = login(ADMIN, ADMIN_PW)
    with Session(engine) as s:
        s.add(Account(username=RH_USER, hashed_password=hash_password(RH_PW), role=Role.rh, must_change_password=False))
        s.commit()
    rh = login(RH_USER, RH_PW)

    try:
        # --- Criteres 1 a 3 : charte active (PostgreSQL reel, coupure simulee) ---
        with Session(engine) as s:
            p = Policy(version=f"zz-{X}-1", titre=f"{MARQUEUR} Charte", statut="archivee")
            s.add(p)
            s.flush()
            r1 = ecrire_local(f"chartes/{p.id}/charte.pdf", b"%PDF-1.4\nzz1")
            r2 = ecrire_local(f"chartes/{p.id}/origine.md", b"# zz1")
            refs_a_nettoyer.extend([r1, r2])
            policy_ids.append(p.id)
            p.fichier_ref, p.source_ref = r1, r2
            s.add(p)
            s.commit()
            s.rollback()
            s.info["refs_stockees_confirmation"] = [r1, r2]
            confirmations._nettoyer_refs_stockees(s)
        show("critere 1 (clic, PostgreSQL) : charte commitee avant coupure conservee",
             existe_local(r1) and existe_local(r2))

        old_store = policies_router.store_document
        old_norm = policies_router.charte.normalize
        old_warn = policies_router.charte.avertissement_depot
        created_pid = []
        try:
            def _faux_store(key, data):
                ref = ecrire_local(key, data)
                refs_a_nettoyer.append(ref)
                return ref

            policies_router.store_document = _faux_store
            policies_router.charte.normalize = lambda fn, raw, titre: ("markdown", b"%PDF-1.4\nzz2", 1)
            policies_router.charte.avertissement_depot = lambda pdf: None
            with Session(engine) as s:
                vrai_commit = s.commit

                def _commit_puis_coupure():
                    vrai_commit()
                    raise OperationalError("COMMIT", {}, Exception("connexion coupee"))

                s.commit = _commit_puis_coupure
                active_globale = s.exec(select(Policy).where(Policy.entite_id == None, Policy.statut == "active")).first()  # noqa: E711
                active_globale_id = active_globale.id if active_globale is not None else None
                r2_pdf = r2_src = None
                try:
                    try:
                        policies_router.upload_policy(
                            file=UploadFile(filename="charte.md", file=BytesIO(b"# zz2")),
                            titre=f"{MARQUEUR} Ecran", entite_id=None,
                            session=s, account=Account(username=ADMIN, hashed_password="x", role=Role.informatique), scope=GLOBAL,
                        )
                    except OperationalError:
                        pass
                    p2 = s.exec(select(Policy).where(Policy.titre == f"{MARQUEUR} Ecran")).first()
                    if p2 is not None:
                        created_pid.append(p2.id)
                        policy_ids.append(p2.id)
                        r2_pdf, r2_src = p2.fichier_ref, p2.source_ref
                finally:
                    # Restaure la charte active d'origine meme si l'essai echoue au milieu.
                    if active_globale_id is not None:
                        s.rollback()
                        p2_rest = s.exec(select(Policy).where(Policy.titre == f"{MARQUEUR} Ecran")).first()
                        if p2_rest is not None and p2_rest.statut == "active":
                            p2_rest.statut = "archivee"
                            s.add(p2_rest)
                            s.flush()
                        ancienne = s.get(Policy, active_globale_id)
                        if ancienne is not None and ancienne.statut != "active":
                            ancienne.statut = "active"
                            s.add(ancienne)
                        s.commit()
            show("critere 2 (ecran, PostgreSQL) : charte commitee avant coupure conservee",
                 bool(r2_pdf and r2_src and existe_local(r2_pdf) and existe_local(r2_src)))
        finally:
            policies_router.store_document = old_store
            policies_router.charte.normalize = old_norm
            policies_router.charte.avertissement_depot = old_warn

        r3_pdf = ecrire_local(f"chartes/zz_fail_{X}/charte.pdf", b"%PDF-1.4\nzz3")
        r3_src = ecrire_local(f"chartes/zz_fail_{X}/origine.md", b"# zz3")
        refs_a_nettoyer.extend([r3_pdf, r3_src])
        with Session(engine) as s:
            s.info["refs_stockees_confirmation"] = [r3_pdf, r3_src]
            confirmations._nettoyer_refs_stockees(s)
        show("critere 3 (PostgreSQL) : rollback reel sans ligne en base efface les fichiers",
             not existe_local(r3_pdf) and not existe_local(r3_src))

        # --- Preparation fichiers de quarantaine (echus) ---
        ref_q1 = ecrire_local(f"A_PURGER/ZZS5_{X}_q1.pdf", b"%PDF-1.4\nq1")
        ref_q2 = ecrire_local(f"A_PURGER/ZZS5_{X}_q2.pdf", b"%PDF-1.4\nq2")
        refs_a_nettoyer.extend([ref_q1, ref_q2])
        hier = jour_local() - timedelta(days=1)
        emp1 = hashlib.sha256(b"%PDF-1.4\nq1").hexdigest()
        emp2 = hashlib.sha256(b"%PDF-1.4\nq2").hexdigest()
        with Session(engine) as s:
            d1 = PurgeDocument(reference=f"local:ZZS5_{X}_q1.pdf", reference_quarantaine=ref_q1,
                               moteur="local", type_doc="pdf_scelle", empreinte=emp1, echeance=hier, statut="quarantaine")
            d2 = PurgeDocument(reference=f"local:ZZS5_{X}_q2.pdf", reference_quarantaine=ref_q2,
                               moteur="local", type_doc="pdf_scelle", empreinte=emp2, echeance=hier, statut="quarantaine")
            s.add(d1)
            s.add(d2)
            s.commit()
            d1_id, d2_id = d1.id, d2.id
            purge_ids.extend([d1_id, d2_id])

        # --- Critere 9 : compte rh refuse (403) sans toucher ni tracer ---
        calme()
        borne_log = dernier(AuditLog)
        st, _ = j("POST", "/rgpd/quarantaine/supprimer", {"ids": [d1_id]}, token=rh)
        time.sleep(0.5)
        with Session(engine) as s:
            d1_rel = s.get(PurgeDocument, d1_id)
        t_int = traces_depuis(borne_log, ("rgpd_document_suppression_demande", "rgpd_document_supprime"))
        show("critere 9 : compte rh -> 403, fichier intact, aucune intention",
             st == 403 and existe_local(ref_q1) and d1_rel is not None and len(t_int) == 0,
             f"status={st} traces={len(t_int)}")

        # --- Critere 4 : journal bloque + POST /rgpd/quarantaine/supprimer -> 503 ---
        borne_log = dernier(AuditLog)
        with journal_bloque():
            st, _ = j("POST", "/rgpd/quarantaine/supprimer", {"ids": [d1_id]}, token=adm)
        with Session(engine) as s:
            d1_rel = s.get(PurgeDocument, d1_id)
        show("critere 4 : journal bloque + quarantaine/supprimer -> 503, fichier intact, ligne inchangee",
             st == 503 and existe_local(ref_q1) and d1_rel is not None and d1_rel.statut == "quarantaine",
             f"status={st}")
        calme()

        # --- Critere 5 : journal bloque ENTRE l'effacement et la trace -> resultat en file, aucune erreur ---
        borne_file = dernier(AuditAttente)
        borne_log = dernier(AuditLog)
        verrou_holder = {}
        old_del = purge.delete_document

        def _del_puis_bloquer(ref):
            ok = old_del(ref)
            if ok and "conn" not in verrou_holder:
                c = engine.connect()
                c.execute(text("SELECT pg_advisory_lock(:c)"), {"c": VERROU_CHAINE})
                verrou_holder["conn"] = c
            return ok

        try:
            purge.delete_document = _del_puis_bloquer
            with Session(engine) as s:
                res = purge.supprimer_echus(s, ADMIN, ids=[d2_id])
        finally:
            purge.delete_document = old_del
            if "conn" in verrou_holder:
                verrou_holder["conn"].execute(text("SELECT pg_advisory_unlock(:c)"), {"c": VERROU_CHAINE})
                verrou_holder["conn"].close()
        with Session(engine) as s:
            d2_rel = s.get(PurgeDocument, d2_id)
        en_file_res = traces_file_depuis(borne_file, ("rgpd_document_supprime",))
        en_log_int = traces_depuis(borne_log, ("rgpd_document_suppression_demande",))
        show("critere 5 : journal bloque apres effacement -> resultat en file, ligne supprimee, sans erreur",
             res["supprimes"] == 1 and d2_rel is None and not existe_local(ref_q2)
             and len(en_file_res) == 1 and len(en_log_int) == 1,
             f"res={res} file={len(en_file_res)} int={len(en_log_int)}")
        calme()

        # --- Critere 6 : journal bloque + POST /rgpd/purge -> 503, rien supprime, rien deplace ---
        ref_src_p = ecrire_local(f"ZZS5_{X}/remise_p.pdf", b"%PDF-1.4\npurge")
        refs_a_nettoyer.append(ref_src_p)
        with Session(engine) as s:
            u = User(nom=MARQUEUR, prenom="ZZ", matricule=f"ZZS5-{X}",
                     statut=EmployeeStatus.sorti, date_sortie=date(2020, 1, 1))
            s.add(u)
            s.flush()
            user_ids.append(u.id)
            asg = Assignment(user_id=u.id)
            s.add(asg)
            s.flush()
            s.add(Signature(assignment_id=asg.id, ged_reference=ref_src_p,
                            empreinte_doc=hashlib.sha256(b"%PDF-1.4\npurge").hexdigest()))
            s.commit()
            u_id = u.id
        with journal_bloque():
            st, _ = j("POST", "/rgpd/purge", {"ids": [u_id]}, token=adm)
        with Session(engine) as s:
            u_rel = s.get(User, u_id)
        show("critere 6 : journal bloque + POST /rgpd/purge -> 503, salarie et fichier intacts",
             st == 503 and u_rel is not None and existe_local(ref_src_p), f"status={st}")
        calme()

        # --- Complements S5 : deplacer_en_attente ne leve pas, restaurer/confirmer_ged/chartes orphelines -> 503 ---
        ref_mv = ecrire_local(f"ZZS5_{X}/mv.pdf", b"%PDF-1.4\nmv")
        refs_a_nettoyer.append(ref_mv)
        with Session(engine) as s:
            dm = PurgeDocument(reference=ref_mv, moteur="local", type_doc="pdf_scelle",
                               empreinte=hashlib.sha256(b"%PDF-1.4\nmv").hexdigest(),
                               echeance=jour_local(), statut="a_deplacer")
            s.add(dm)
            s.commit()
            dm_id = dm.id
            purge_ids.append(dm_id)
        with journal_bloque():
            with Session(engine) as s:
                res_mv = purge.deplacer_en_attente(s, ADMIN)
        with Session(engine) as s:
            dm_rel = s.get(PurgeDocument, dm_id)
        if dm_rel and dm_rel.reference_quarantaine:
            refs_a_nettoyer.append(dm_rel.reference_quarantaine)
        show("deplacer_en_attente : ne leve pas journal bloque et range en quarantaine",
             res_mv["deplaces"] >= 1 and dm_rel is not None and dm_rel.statut == "quarantaine", res_mv)
        calme()

        with journal_bloque():
            st_rest, _ = j("POST", "/rgpd/quarantaine/restaurer", {"ids": [d1_id]}, token=adm)
        with Session(engine) as s:
            d1_rel = s.get(PurgeDocument, d1_id)
        show("restaurer : journal bloque -> 503, fichier et ligne intacts",
             st_rest == 503 and existe_local(ref_q1) and d1_rel is not None, f"status={st_rest}")
        calme()

        with Session(engine) as s:
            dg = PurgeDocument(reference=f"sharepoint:ZZS5_{X}/g.pdf", moteur="sharepoint",
                               type_doc="pdf_scelle", empreinte="c" * 64,
                               echeance=jour_local(), statut="ged_a_supprimer")
            s.add(dg)
            s.commit()
            dg_id = dg.id
            purge_ids.append(dg_id)
        with journal_bloque():
            st_ged, _ = j("POST", "/rgpd/ged/confirmer", {"ids": [dg_id]}, token=adm)
        with Session(engine) as s:
            dg_rel = s.get(PurgeDocument, dg_id)
        show("confirmer_ged : journal bloque -> 503, ligne intacte",
             st_ged == 503 and dg_rel is not None, f"status={st_ged}")
        calme()

        with planificateur_en_pause():
            ref_orph = ecrire_local(f"chartes/zzs5_orph_{X}/charte.pdf", b"%PDF-1.4\norph")
            refs_a_nettoyer.append(ref_orph)
            _, key_orph = filestore.parse_reference(ref_orph)
            path_orph = filestore.get_backend("local")._path(key_orph)
            vieux_ts = (datetime.now(timezone.utc) - timedelta(hours=30)).timestamp()
            os.utime(path_orph, (vieux_ts, vieux_ts))
            code_orph = 0
            with journal_bloque():
                try:
                    with Session(engine) as s:
                        purge.purger_chartes_orphelines(s, actor="systeme")
                except JournalOccupe as exc:
                    code_orph = exc.status_code
            show("purger_chartes_orphelines : journal bloque -> 503, fichier intact",
                 code_orph == 503 and existe_local(ref_orph), f"status={code_orph}")
        calme()

        # Suppression nominale apres retour a la normale (critere 4 suite)
        borne_log = dernier(AuditLog)
        st, r_ok = j("POST", "/rgpd/quarantaine/supprimer", {"ids": [d1_id]}, token=adm)
        t_seq = [t.action for t in traces_depuis(borne_log, ("rgpd_document_suppression_demande", "rgpd_document_supprime"))]
        calme()
        t_file_apres = [t.action for t in traces_depuis(borne_log, ("rgpd_document_suppression_demande", "rgpd_document_supprime"))]
        show("supprimer_echus nominal : intention puis resultat traces",
             st == 200 and r_ok["supprimes"] == 1 and not existe_local(ref_q1)
             and t_file_apres == ["rgpd_document_suppression_demande", "rgpd_document_supprime"],
             f"status={st} r={r_ok} traces={t_file_apres}")

        # --- Point 3 : critere 5 durci (refus d'insertion dans audit_attente -> ligne et trace echouent ensemble) ---
        ref_atom = ecrire_local(f"A_PURGER/ZZS5_{X}_atom.pdf", b"%PDF-1.4\natom")
        refs_a_nettoyer.append(ref_atom)
        with Session(engine) as s:
            d_atom = PurgeDocument(reference=f"local:ZZS5_{X}_atom.pdf", reference_quarantaine=ref_atom,
                                   moteur="local", type_doc="pdf_scelle",
                                   empreinte=hashlib.sha256(b"%PDF-1.4\natom").hexdigest(),
                                   echeance=hier, statut="quarantaine")
            s.add(d_atom)
            s.commit()
            d_atom_id = d_atom.id
            purge_ids.append(d_atom_id)
        with engine.begin() as c:
            c.execute(text("CREATE OR REPLACE FUNCTION zz_refus_file() RETURNS trigger LANGUAGE plpgsql AS "
                           "$$ BEGIN RAISE EXCEPTION 'zz_refus_file'; END $$"))
            c.execute(text("CREATE TRIGGER zz_refus_file BEFORE INSERT ON audit_attente "
                           "FOR EACH ROW EXECUTE FUNCTION zz_refus_file()"))
        atom_err = False
        try:
            with Session(engine) as s:
                purge.supprimer_echus(s, ADMIN, ids=[d_atom_id])
        except Exception:  # noqa: BLE001
            atom_err = True
        finally:
            with engine.begin() as c:
                c.execute(text("DROP TRIGGER IF EXISTS zz_refus_file ON audit_attente"))
                c.execute(text("DROP FUNCTION IF EXISTS zz_refus_file()"))
        with Session(engine) as s:
            d_atom_rel = s.get(PurgeDocument, d_atom_id)
        show("critere 5 durci : refus d'insertion dans audit_attente -> exception et ligne conservee",
             atom_err and d_atom_rel is not None, f"err={atom_err} ligne={d_atom_rel is not None}")
        calme()

        # Meme controle sur restaurer : refus d'insertion dans audit_attente -> exception et ligne conservee.
        ref_ratom = ecrire_local(f"A_PURGER/ZZS5_{X}_ratom.pdf", b"%PDF-1.4\nratom")
        ref_ratom_orig = f"local:ZZS5_{X}_ratom.pdf"
        refs_a_nettoyer.extend([ref_ratom, ref_ratom_orig])
        with Session(engine) as s:
            d_ratom = PurgeDocument(reference=ref_ratom_orig, reference_quarantaine=ref_ratom,
                                    moteur="local", type_doc="pdf_scelle",
                                    empreinte=hashlib.sha256(b"%PDF-1.4\nratom").hexdigest(),
                                    echeance=hier, statut="quarantaine")
            s.add(d_ratom)
            s.commit()
            d_ratom_id = d_ratom.id
            purge_ids.append(d_ratom_id)
        with engine.begin() as c:
            c.execute(text("CREATE OR REPLACE FUNCTION zz_refus_file() RETURNS trigger LANGUAGE plpgsql AS "
                           "$$ BEGIN RAISE EXCEPTION 'zz_refus_file'; END $$"))
            c.execute(text("CREATE TRIGGER zz_refus_file BEFORE INSERT ON audit_attente "
                           "FOR EACH ROW EXECUTE FUNCTION zz_refus_file()"))
        ratom_err = False
        try:
            with Session(engine) as s:
                purge.restaurer(s, ADMIN, ids=[d_ratom_id])
        except Exception:  # noqa: BLE001
            ratom_err = True
        finally:
            with engine.begin() as c:
                c.execute(text("DROP TRIGGER IF EXISTS zz_refus_file ON audit_attente"))
                c.execute(text("DROP FUNCTION IF EXISTS zz_refus_file()"))
        with Session(engine) as s:
            d_ratom_rel = s.get(PurgeDocument, d_ratom_id)
        show("critere 5 durci (restaurer) : refus d'insertion dans audit_attente -> exception et ligne conservee",
             ratom_err and d_ratom_rel is not None, f"err={ratom_err} ligne={d_ratom_rel is not None}")
        calme()

        # --- Point 2 : gestes simultanes (deux suppressions, deux restaurations, croisees, deux rangements) ---
        def _creer_doc(tag, statut="quarantaine", echeance=hier):
            if statut == "quarantaine":
                ref_orig = f"local:ZZS5_{X}/{tag}.pdf"
                ref_q = ecrire_local(f"A_PURGER/ZZS5_{X}/{tag}.pdf", f"%PDF-1.4\n{tag}".encode())
                refs_a_nettoyer.extend([ref_orig, ref_q])
            else:
                ref_orig = ecrire_local(f"ZZS5_{X}/{tag}.pdf", f"%PDF-1.4\n{tag}".encode())
                ref_q = None
                refs_a_nettoyer.append(ref_orig)
            emp = hashlib.sha256(f"%PDF-1.4\n{tag}".encode()).hexdigest()
            with Session(engine) as s:
                d = PurgeDocument(reference=ref_orig, reference_quarantaine=ref_q, moteur="local",
                                  type_doc="pdf_scelle", empreinte=emp, echeance=echeance, statut=statut)
                s.add(d)
                s.commit()
                purge_ids.append(d.id)
                return d.id, ref_orig, ref_q, emp

        def _courir(fn1, fn2):
            barriere = threading.Barrier(2)
            out = [None, None]
            errs = [None, None]

            def _wrap(idx, fn):
                try:
                    barriere.wait(timeout=10)
                    with Session(engine) as s:
                        out[idx] = fn(s)
                except Exception as exc:  # noqa: BLE001
                    errs[idx] = exc

            t1 = threading.Thread(target=_wrap, args=(0, fn1))
            t2 = threading.Thread(target=_wrap, args=(1, fn2))
            t1.start()
            t2.start()
            t1.join(timeout=30)
            t2.join(timeout=30)
            return out, errs

        # 2a. Deux suppressions simultanees
        s_id, _, s_q, s_emp = _creer_doc("conc_sup")
        borne = dernier(AuditLog)
        old_del2 = purge.delete_document
        purge.delete_document = lambda ref: (time.sleep(0.2), old_del2(ref))[1]
        try:
            out, errs = _courir(
                lambda s: purge.supprimer_echus(s, ADMIN, ids=[s_id]),
                lambda s: purge.supprimer_echus(s, ADMIN, ids=[s_id]),
            )
        finally:
            purge.delete_document = old_del2
        calme()
        t_sup = [t for t in traces_depuis(borne, ("rgpd_document_supprime",)) if t.target == s_emp]
        show("concurrence : deux suppressions simultanees sans 500, une seule suppression tracee",
             errs == [None, None] and sum(o["supprimes"] for o in out) == 1
             and not existe_local(s_q) and len(t_sup) == 1,
             f"errs={errs} out={out} traces={len(t_sup)}")

        # 2b. Deux restaurations simultanees
        r_id, r_orig, r_q, r_emp = _creer_doc("conc_rest")
        borne = dernier(AuditLog)
        old_sortir = purge.sortir_de_quarantaine
        purge.sortir_de_quarantaine = lambda ref: (time.sleep(0.2), old_sortir(ref))[1]
        try:
            out, errs = _courir(
                lambda s: purge.restaurer(s, ADMIN, ids=[r_id]),
                lambda s: purge.restaurer(s, ADMIN, ids=[r_id]),
            )
        finally:
            purge.sortir_de_quarantaine = old_sortir
        calme()
        t_rest = [t for t in traces_depuis(borne, ("rgpd_document_restaure",)) if t.target == r_emp]
        show("concurrence : deux restaurations simultanees sans 500, une seule restauration tracee",
             errs == [None, None] and sum(o["restaures"] for o in out) == 1
             and existe_local(r_orig) and len(t_rest) == 1,
             f"errs={errs} out={out} traces={len(t_rest)}")

        # 2c. Suppression croisee avec restauration
        x_id, x_orig, x_q, x_emp = _creer_doc("conc_croise")
        borne = dernier(AuditLog)
        old_del3 = purge.delete_document
        old_sortir3 = purge.sortir_de_quarantaine
        purge.delete_document = lambda ref: (time.sleep(0.2), old_del3(ref))[1]
        purge.sortir_de_quarantaine = lambda ref: (time.sleep(0.2), old_sortir3(ref))[1]
        try:
            out, errs = _courir(
                lambda s: purge.supprimer_echus(s, ADMIN, ids=[x_id]),
                lambda s: purge.restaurer(s, ADMIN, ids=[x_id]),
            )
        finally:
            purge.delete_document = old_del3
            purge.sortir_de_quarantaine = old_sortir3
        calme()
        t_croise = [t.action for t in traces_depuis(borne, ("rgpd_document_supprime", "rgpd_document_restaure")) if t.target == x_emp]
        sup_ok = (t_croise == ["rgpd_document_supprime"] and not existe_local(x_orig) and not existe_local(x_q))
        rest_ok = (t_croise == ["rgpd_document_restaure"] and existe_local(x_orig) and not existe_local(x_q))
        show("concurrence : suppression croisee avec restauration, trace coherente avec le fichier",
             errs == [None, None] and out[0]["supprimes"] + out[1]["restaures"] == 1
             and out[0]["echecs"] == 0 and out[1]["echecs"] == 0 and (sup_ok or rest_ok),
             f"errs={errs} out={out} traces={t_croise}")

        # 2d. Deux rangements simultanes
        m_id, m_orig, _, m_emp = _creer_doc("conc_mv", statut="a_deplacer", echeance=jour_local())
        old_mv = purge.mettre_en_quarantaine
        purge.mettre_en_quarantaine = lambda ref: (time.sleep(0.2), old_mv(ref))[1]
        try:
            out, errs = _courir(
                lambda s: purge.deplacer_en_attente(s, ADMIN),
                lambda s: purge.deplacer_en_attente(s, ADMIN),
            )
        finally:
            purge.mettre_en_quarantaine = old_mv
        with Session(engine) as s:
            m_rel = s.get(PurgeDocument, m_id)
        if m_rel and m_rel.reference_quarantaine:
            refs_a_nettoyer.append(m_rel.reference_quarantaine)
        show("concurrence : deux rangements simultanes, PDF toujours suivi en quarantaine",
             errs == [None, None] and sum(o["deplaces"] for o in out) == 1
             and m_rel is not None and m_rel.statut == "quarantaine"
             and existe_local(m_rel.reference_quarantaine),
             f"errs={errs} out={out} statut={m_rel.statut if m_rel else None}")
        calme()

        # --- Point 4 : message JournalOccupe honnete en cours de lot (suppression et restauration) ---
        b1_id, _, _, _ = _creer_doc("lot_sup_1")
        b2_id, _, _, _ = _creer_doc("lot_sup_2")
        vh = {}
        old_del4 = purge.delete_document

        def _del_puis_lock4(ref):
            ok = old_del4(ref)
            if ok and "conn" not in vh:
                c = engine.connect()
                c.execute(text("SELECT pg_advisory_lock(:c)"), {"c": VERROU_CHAINE})
                vh["conn"] = c
            return ok

        msg_sup = ""
        try:
            purge.delete_document = _del_puis_lock4
            with Session(engine) as s:
                purge.supprimer_echus(s, ADMIN, ids=[b1_id, b2_id])
        except JournalOccupe as exc:
            msg_sup = str(exc.detail)
        finally:
            purge.delete_document = old_del4
            if "conn" in vh:
                vh["conn"].execute(text("SELECT pg_advisory_unlock(:c)"), {"c": VERROU_CHAINE})
                vh["conn"].close()
        show("point 4 (suppression) : journal bloque en cours de lot -> nombre fait et relance",
             "1 document(s)" in msg_sup and "supprim" in msg_sup and "relancez" in msg_sup.lower()
             and "rien n'a" not in msg_sup.lower(),
             msg_sup)
        calme()

        br1_id, _, _, _ = _creer_doc("lot_rest_1")
        br2_id, _, _, _ = _creer_doc("lot_rest_2")
        vh2 = {}
        old_sortir4 = purge.sortir_de_quarantaine

        def _sortir_puis_lock4(ref):
            res_s = old_sortir4(ref)
            if "conn" not in vh2:
                c = engine.connect()
                c.execute(text("SELECT pg_advisory_lock(:c)"), {"c": VERROU_CHAINE})
                vh2["conn"] = c
            return res_s

        msg_rest = ""
        try:
            purge.sortir_de_quarantaine = _sortir_puis_lock4
            with Session(engine) as s:
                purge.restaurer(s, ADMIN, ids=[br1_id, br2_id])
        except JournalOccupe as exc:
            msg_rest = str(exc.detail)
        finally:
            purge.sortir_de_quarantaine = old_sortir4
            if "conn" in vh2:
                vh2["conn"].execute(text("SELECT pg_advisory_unlock(:c)"), {"c": VERROU_CHAINE})
                vh2["conn"].close()
        show("point 4 (restauration) : journal bloque en cours de lot -> nombre fait et relance",
             "1 document(s)" in msg_rest and "restaur" in msg_rest and "relancez" in msg_rest.lower()
             and "rien n'a" not in msg_rest.lower(),
             msg_rest)
        calme()
    finally:
        nettoyer(refs_a_nettoyer, policy_ids, user_ids, purge_ids)
        calme()

    print(f"ECHECS: {fails}", flush=True)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
