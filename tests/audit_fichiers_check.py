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

from app import confirmations, filestore, purge  # noqa: E402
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
    finally:
        nettoyer(refs_a_nettoyer, policy_ids, user_ids, purge_ids)
        calme()

    print(f"ECHECS: {fails}", flush=True)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
