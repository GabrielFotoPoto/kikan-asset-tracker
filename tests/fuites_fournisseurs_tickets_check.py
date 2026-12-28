# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini).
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
"""Integration PostgreSQL 19 du lot FB.3 : creation de ticket depuis une proposition
de fuite fournisseur, concurrence reelle (double clic), cases a cocher, droits 404,
anonymisation, purge de proposition et cascade.

Donnees fictives ZZ-TEST-*, nettoyees en fin d'execution. ASCII strict.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
import os
import sys
import threading
import urllib.error
import urllib.request

sys.path.insert(0, "/app")

from sqlalchemy import delete  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import (  # noqa: E402
    fuites_fournisseurs_service as veille_service,
    tickets as tickets_svc,
)
from app.auth import hash_password  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import (  # noqa: E402
    Account,
    AccountScope,
    AuditLog,
    Entite,
    FuiteProposition,
    FuiteTicketAction,
    Role,
    Ticket,
    TicketSecurityDetail,
    User,
    utcnow,
)

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
PW = "Sec-Test-Passw0rd-2026!"
CODES_ATTENDUS = [
    "contacter_fournisseur",
    "verifier_donnees",
    "renouveler_acces",
    "prevenir_hameconnage",
    "saisir_dpo",
]

fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (f" ({detail})" if detail else ""))


def call(method, path, payload=None, cookie=None):
    h = {"Content-Type": "application/json", "X-Kikan-Request": "1"}
    if cookie:
        h["Cookie"] = "kikan_session=" + cookie
    req = urllib.request.Request(
        B + path,
        data=json.dumps(payload).encode("utf-8") if payload is not None else None,
        headers=h,
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read().decode("utf-8")
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8")
        try:
            data = json.loads(raw) if raw else None
        except Exception:
            data = raw
        return e.code, data


def login(username, password):
    req = urllib.request.Request(
        B + "/auth/login",
        data=json.dumps({"username": username, "password": password}).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Kikan-Request": "1"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        for hdr in r.headers.get_all("Set-Cookie") or []:
            if hdr.startswith("kikan_session="):
                return hdr.split(";", 1)[0].split("=", 1)[1]
    raise RuntimeError(f"cookie de session absent pour {username}")


def _creer_compte(session: Session, username: str, role: Role, *, email: str | None = None, user_id: int | None = None) -> Account:
    existant = session.exec(select(Account).where(Account.username == username)).first()
    if existant:
        session.exec(delete(AccountScope).where(AccountScope.account_id == existant.id))
        session.delete(existant)
        session.commit()
    acc = Account(
        username=username,
        hashed_password=hash_password(PW),
        role=role,
        actif=True,
        email=email,
        portee_globale=True,
        user_id=user_id,
    )
    session.add(acc)
    session.commit()
    session.refresh(acc)
    return acc


def main():
    crees_tickets: list[int] = []
    crees_props: list[int] = []
    crees_entites: list[int] = []
    crees_comptes: list[str] = [
        "zz-test-fb3-it",
        "zz-test-fb3-it2",
        "zz-test-fb3-rh",
        "zz-test-fb3-lec",
        "zz-test-fb3-dem",
    ]
    sal_id = None

    try:
        with Session(engine) as session:
            ent_inact = session.exec(select(Entite).where(Entite.code == "ZZ-TEST-FB3-INACT")).first()
            if ent_inact is None:
                ent_inact = Entite(code="ZZ-TEST-FB3-INACT", nom="Entite Inactive ZZ-TEST", actif=False)
                session.add(ent_inact)
                session.commit()
                session.refresh(ent_inact)
            ent_inact_id = ent_inact.id
            crees_entites.append(ent_inact_id)

            sal = session.exec(select(User).where(User.matricule == "ZZ-TEST-FB3-01")).first()
            if sal is None:
                sal = User(nom="ZZ-TEST-FB3", prenom="Demo", matricule="ZZ-TEST-FB3-01", email="dem-fb3@exemple.test")
                session.add(sal)
                session.commit()
                session.refresh(sal)
            sal_id = sal.id

            it1 = _creer_compte(session, "zz-test-fb3-it", Role.informatique, email="it-fb3@exemple.test")
            it2 = _creer_compte(session, "zz-test-fb3-it2", Role.informatique, email="it2-fb3@exemple.test")
            _creer_compte(session, "zz-test-fb3-rh", Role.rh, email="rh-fb3@exemple.test")
            _creer_compte(session, "zz-test-fb3-lec", Role.lecture, email="lec-fb3@exemple.test")
            _creer_compte(session, "zz-test-fb3-dem", Role.demandeur, email="dem-fb3@exemple.test", user_id=sal.id)

            now = utcnow()
            prop_conc = FuiteProposition(
                empreinte="zz-test-fb3-conc",
                titre="FournisseurAlpha ZZ-TEST - revendication",
                niveau="credible",
                confirme=False,
                publie_le=now - timedelta(days=1),
                lu_le=now,
                fournisseur_touche="FournisseurAlpha ZZ-TEST",
                lien="https://frenchbreaches.com/zz-test-fb3-conc",
                statut="a_valider",
            )
            prop_ecart = FuiteProposition(
                empreinte="zz-test-fb3-ecart",
                titre="FournisseurEcarte ZZ-TEST",
                niveau="confirmed",
                confirme=True,
                publie_le=now,
                lu_le=now,
                fournisseur_touche="FournisseurEcarte ZZ-TEST",
                lien="https://frenchbreaches.com/zz-test-fb3-ecart",
                statut="ecarte",
                traite_le=now,
            )
            prop_second = FuiteProposition(
                empreinte="zz-test-fb3-second",
                titre="FournisseurSecond ZZ-TEST",
                niveau="confirmed",
                confirme=True,
                publie_le=now,
                lu_le=now,
                fournisseur_touche="FournisseurSecond ZZ-TEST",
                lien="https://frenchbreaches.com/zz-test-fb3-second",
                statut="a_valider",
            )
            session.add(prop_conc)
            session.add(prop_ecart)
            session.add(prop_second)
            session.commit()
            session.refresh(prop_conc)
            session.refresh(prop_ecart)
            session.refresh(prop_second)
            prop_conc_id = prop_conc.id
            prop_ecart_id = prop_ecart.id
            prop_second_id = prop_second.id
            crees_props.extend([prop_conc_id, prop_ecart_id, prop_second_id])

            ticket_normal = tickets_svc.creer_ticket(
                session, it1, nature_code="autre", titre="Ticket sans checklist ZZ-TEST"
            )
            ticket_normal_id = ticket_normal.id
            crees_tickets.append(ticket_normal_id)

        ck_it = login("zz-test-fb3-it", PW)
        ck_it2 = login("zz-test-fb3-it2", PW)
        ck_rh = login("zz-test-fb3-rh", PW)
        ck_lec = login("zz-test-fb3-lec", PW)
        ck_dem = login("zz-test-fb3-dem", PW)

        corps_ok = {"titre": "Ticket personnalise ZZ-TEST", "entite_id": None, "criticite": "haute"}

        # 1. Droits 401/404/422 sur POST
        st_anon, _ = call("POST", f"/fuites-fournisseurs/propositions/{prop_conc_id}/ticket", corps_ok)
        show("POST sans auth -> 401", st_anon == 401, f"status={st_anon}")
        for nom, ck in (("rh", ck_rh), ("lecture", ck_lec), ("demandeur", ck_dem)):
            st, _ = call("POST", f"/fuites-fournisseurs/propositions/{prop_conc_id}/ticket", corps_ok, cookie=ck)
            show(f"POST role {nom} -> 404", st == 404, f"status={st}")

        st_extra, _ = call(
            "POST",
            f"/fuites-fournisseurs/propositions/{prop_conc_id}/ticket",
            {**corps_ok, "champ_en_trop": 1},
            cookie=ck_it,
        )
        show("POST extra=forbid -> 422", st_extra == 422, f"status={st_extra}")

        st_crit, _ = call(
            "POST",
            f"/fuites-fournisseurs/propositions/{prop_conc_id}/ticket",
            {"titre": "Test ZZ-TEST", "entite_id": None, "criticite": "basse"},
            cookie=ck_it,
        )
        show("POST criticite hors CRITICITES ('basse') -> 422", st_crit == 422, f"status={st_crit}")

        st_ent_inc, _ = call(
            "POST",
            f"/fuites-fournisseurs/propositions/{prop_conc_id}/ticket",
            {"titre": "Test ZZ-TEST", "entite_id": 999999, "criticite": "moyenne"},
            cookie=ck_it,
        )
        show("POST entite inconnue -> 404", st_ent_inc == 404, f"status={st_ent_inc}")

        st_ent_inact, _ = call(
            "POST",
            f"/fuites-fournisseurs/propositions/{prop_conc_id}/ticket",
            {"titre": "Test ZZ-TEST", "entite_id": ent_inact_id, "criticite": "moyenne"},
            cookie=ck_it,
        )
        show("POST entite inactive -> 404", st_ent_inact == 404, f"status={st_ent_inact}")

        st_409, _ = call("POST", f"/fuites-fournisseurs/propositions/{prop_ecart_id}/ticket", corps_ok, cookie=ck_it)
        show("POST proposition ecartee -> 409", st_409 == 409, f"status={st_409}")

        st_404, _ = call("POST", "/fuites-fournisseurs/propositions/999999/ticket", corps_ok, cookie=ck_it)
        show("POST proposition inconnue -> 404", st_404 == 404, f"status={st_404}")

        st_titre_vide, _ = call(
            "POST",
            f"/fuites-fournisseurs/propositions/{prop_second_id}/ticket",
            {"titre": " \n\t ", "entite_id": None, "criticite": "moyenne"},
            cookie=ck_it,
        )
        show("POST titre vide apres nettoyage -> 422", st_titre_vide == 422, f"status={st_titre_vide}")

        # 2. Double clic simultane sur PostgreSQL -> 1 seul ticket, 201 + 200
        barriere = threading.Barrier(2)

        def _cliquer(ck, body):
            barriere.wait(timeout=10)
            return call("POST", f"/fuites-fournisseurs/propositions/{prop_conc_id}/ticket", body, cookie=ck)

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_cliquer, ck_it, corps_ok)
            f2 = pool.submit(_cliquer, ck_it2, corps_ok)
            r1 = f1.result(timeout=30)
            r2 = f2.result(timeout=30)

        statuses = sorted([r1[0], r2[0]])
        bodies = [r1[1], r2[1]]
        tids = {b["ticket_id"] for b in bodies if isinstance(b, dict) and "ticket_id" in b}
        dejas = sorted(b["deja_cree"] for b in bodies if isinstance(b, dict) and "deja_cree" in b)
        show("double clic simultane -> 200 et 201", statuses == [200, 201], f"statuses={statuses}")
        show("double clic simultane -> un seul ticket_id", len(tids) == 1, f"tids={tids}")
        show("double clic simultane -> deja_cree False et True", dejas == [False, True], f"dejas={dejas}")

        tid = next(iter(tids))
        crees_tickets.append(tid)

        # Second appel sequentiel avec un corps different (y compris entite inconnue) -> 200 deja_cree=True, corps ignore
        st_idem, b_idem = call(
            "POST",
            f"/fuites-fournisseurs/propositions/{prop_conc_id}/ticket",
            {"titre": "Corps ignore ZZ-TEST", "entite_id": 999999, "criticite": "faible"},
            cookie=ck_it,
        )
        show(
            "second appel ignore le corps -> 200 deja_cree=True",
            st_idem == 200 and b_idem == {"ticket_id": tid, "deja_cree": True},
            f"status={st_idem} body={b_idem}",
        )

        # 3. Contenu du ticket, niveau_securite, audit sans titre ni nom
        with Session(engine) as session:
            t = session.get(Ticket, tid)
            sec = session.get(TicketSecurityDetail, tid)
            show("ticket niveau_securite == signale", t is not None and t.niveau_securite == "signale")
            show("ticket titre modifie + entite_id None + criticite haute", t is not None and t.titre == "Ticket personnalise ZZ-TEST" and t.entite_id is None and t.criticite == "haute")
            show("ticket garde titre d'origine dans description", t is not None and "FournisseurAlpha ZZ-TEST - revendication" in (t.description or ""))
            show("ticket security detail cree", sec is not None and sec.signale_par == "informatique")
            show("ticket mention Revendication non confirmee", t is not None and "Revendication, non confirm" in (t.description or ""))
            auds = session.exec(
                select(AuditLog).where(
                    AuditLog.action == "fuites_proposition_ticket_cree",
                    AuditLog.target == f"fuites-fournisseurs/propositions/{prop_conc_id}",
                )
            ).all()
            show("une seule trace d'audit pour le double clic", len(auds) == 1, f"len={len(auds)}")
            if auds:
                txt = f"{auds[0].target} {auds[0].detail}"
                show("audit sans titre ni nom fournisseur", "FournisseurAlpha" not in txt, txt)

            # Destinataires alertes securite : informatique seule
            dests = tickets_svc.destinataires_alerte_securite(session)
            show(
                "alertes securite sans rh/lecture/demandeur",
                "rh-fb3@exemple.test" not in dests
                and "lec-fb3@exemple.test" not in dests
                and "dem-fb3@exemple.test" not in dests
                and "it-fb3@exemple.test" in dests,
            )

        # 4. Visibilite du ticket : invisible pour rh, lecture, demandeur
        for nom, ck in (("rh", ck_rh), ("lecture", ck_lec)):
            st_l, _ = call("GET", "/tickets", cookie=ck)
            st_d, _ = call("GET", f"/tickets/{tid}", cookie=ck)
            show(f"ticket invisible pour {nom}", st_l == 403 and st_d == 403, f"list={st_l} detail={st_d}")
        st_dem_l, body_dem_l = call("GET", "/tickets", cookie=ck_dem)
        st_dem_d, _ = call("GET", f"/tickets/{tid}", cookie=ck_dem)
        show("ticket invisible pour demandeur", st_dem_l == 200 and body_dem_l["total"] == 0 and st_dem_d == 404)

        # 5. GET actions (5 actions + liste vide pour ticket normal + 404 autres roles)
        st_act, body_act = call("GET", f"/fuites-fournisseurs/tickets/{tid}/actions", cookie=ck_it)
        show(
            "GET actions renvoie les 5 codes dans l'ordre",
            st_act == 200 and [a["code"] for a in body_act["actions"]] == CODES_ATTENDUS,
        )
        st_vide, body_vide = call("GET", f"/fuites-fournisseurs/tickets/{ticket_normal_id}/actions", cookie=ck_it)
        show("GET actions sur ticket sans liste -> []", st_vide == 200 and body_vide == {"actions": []})

        aid = body_act["actions"][0]["id"]
        for nom, ck in (("rh", ck_rh), ("lecture", ck_lec), ("demandeur", ck_dem)):
            st_g, _ = call("GET", f"/fuites-fournisseurs/tickets/{tid}/actions", cookie=ck)
            st_p, _ = call("PUT", f"/fuites-fournisseurs/tickets/{tid}/actions/{aid}", {"fait": True}, cookie=ck)
            show(f"GET/PUT actions {nom} -> 404", st_g == 404 and st_p == 404, f"get={st_g} put={st_p}")

        # 6. PUT action + idempotence sans nouvelle trace d'audit
        st_p1, b_p1 = call("PUT", f"/fuites-fournisseurs/tickets/{tid}/actions/{aid}", {"fait": True}, cookie=ck_it2)
        show("PUT action fait=true", st_p1 == 200 and b_p1["fait"] is True and b_p1["fait_par"] == "zz-test-fb3-it2")
        st_p2, b_p2 = call("PUT", f"/fuites-fournisseurs/tickets/{tid}/actions/{aid}", {"fait": True}, cookie=ck_it2)
        show("PUT action idempotent (meme fait_le)", st_p2 == 200 and b_p2["fait_le"] == b_p1["fait_le"])
        with Session(engine) as session:
            nb_aud = len(
                session.exec(
                    select(AuditLog).where(
                        AuditLog.action == "fuites_ticket_action_maj",
                        AuditLog.target == f"tickets/{tid}/actions/{aid}",
                    )
                ).all()
            )
            show("PUT idempotent n'ajoute pas de trace d'audit", nb_aud == 1, f"nb={nb_aud}")

        # 6b. Second ticket avec titre normalise, action d'un autre ticket -> 404, ticket clos/annule -> 409, anonymise -> 409
        st_t2, b_t2 = call(
            "POST",
            f"/fuites-fournisseurs/propositions/{prop_second_id}/ticket",
            {"titre": "  Alerte\n\t  fournisseur   ZZ-TEST  ", "entite_id": None, "criticite": "moyenne"},
            cookie=ck_it,
        )
        show("POST titre avec retours a la ligne et espaces -> 201", st_t2 == 201, f"status={st_t2}")
        tid2 = b_t2["ticket_id"]
        crees_tickets.append(tid2)
        with Session(engine) as session:
            t2_db = session.get(Ticket, tid2)
            show(
                "titre normalise en base (espaces et retours a la ligne reduits)",
                t2_db is not None and t2_db.titre == "Alerte fournisseur ZZ-TEST",
                f"titre={getattr(t2_db, 'titre', None)!r}",
            )

        st_act2, body_act2 = call("GET", f"/fuites-fournisseurs/tickets/{tid2}/actions", cookie=ck_it)
        aid2 = body_act2["actions"][0]["id"]
        st_cross, _ = call("PUT", f"/fuites-fournisseurs/tickets/{tid}/actions/{aid2}", {"fait": True}, cookie=ck_it)
        st_act2_verif, body_act2_verif = call("GET", f"/fuites-fournisseurs/tickets/{tid2}/actions", cookie=ck_it)
        show(
            "PUT action d'un autre ticket -> 404 et action inchangee",
            st_cross == 404 and st_act2_verif == 200 and body_act2_verif["actions"][0]["fait"] is False,
            f"status={st_cross} fait={body_act2_verif['actions'][0]['fait']}",
        )

        msg_clos = "Un ticket ferm\u00e9 ou annul\u00e9 ne peut plus \u00eatre modifi\u00e9"
        for statut_final in ("ferme", "annule"):
            with Session(engine) as session:
                t2_db = session.get(Ticket, tid2)
                t2_db.statut = statut_final
                session.add(t2_db)
                session.commit()
            st_get_fin, b_get_fin = call("GET", f"/fuites-fournisseurs/tickets/{tid2}/actions", cookie=ck_it)
            st_put_fin, b_put_fin = call(
                "PUT", f"/fuites-fournisseurs/tickets/{tid2}/actions/{aid2}", {"fait": True}, cookie=ck_it
            )
            detail_fin = b_put_fin.get("detail") if isinstance(b_put_fin, dict) else b_put_fin
            show(
                f"ticket {statut_final} : GET -> 200, PUT -> 409 meme message que modifier_ticket",
                st_get_fin == 200 and len(b_get_fin["actions"]) == 5 and st_put_fin == 409 and detail_fin == msg_clos,
                f"get={st_get_fin} put={st_put_fin} detail={detail_fin!r}",
            )

        with Session(engine) as session:
            t2_db = session.get(Ticket, tid2)
            tickets_svc.anonymiser_ticket(session, t2_db, now=utcnow())
            session.commit()
        st_anon_post, b_anon_post = call(
            "POST",
            f"/fuites-fournisseurs/propositions/{prop_second_id}/ticket",
            {"titre": "Second clic anon ZZ-TEST", "entite_id": None, "criticite": "moyenne"},
            cookie=ck_it,
        )
        detail_anon = b_anon_post.get("detail") if isinstance(b_anon_post, dict) else b_anon_post
        show(
            "second POST sur ticket anonymise -> 409 meme message",
            st_anon_post == 409 and detail_anon == "Le ticket associ\u00e9 \u00e0 cette proposition n'existe plus",
            f"status={st_anon_post} detail={detail_anon!r}",
        )

        # 7. Suppression du compte it2 -> ON DELETE SET NULL sur fait_par_account_id
        with Session(engine) as session:
            acc2 = session.exec(select(Account).where(Account.username == "zz-test-fb3-it2")).first()
            if acc2:
                session.delete(acc2)
                session.commit()
        st_after_del, b_after_del = call("GET", f"/fuites-fournisseurs/tickets/{tid}/actions", cookie=ck_it)
        show("suppression compte -> fait_par devient None", st_after_del == 200 and b_after_del["actions"][0]["fait_par"] is None)

        # 8. Purge de la proposition -> ticket et actions restent intacts
        with Session(engine) as session:
            p = session.get(FuiteProposition, prop_conc_id)
            p.traite_le = utcnow() - timedelta(days=100)
            session.add(p)
            session.commit()
            veille_service.purger_propositions(session)
            show("proposition purgee", session.get(FuiteProposition, prop_conc_id) is None)
            show("ticket intact apres purge proposition", session.get(Ticket, tid) is not None)
            nb_acts = len(session.exec(select(FuiteTicketAction).where(FuiteTicketAction.ticket_id == tid)).all())
            show("5 actions intactes apres purge proposition", nb_acts == 5, f"nb={nb_acts}")

        # 9. Suppression du ticket -> ON DELETE CASCADE sur fuites_tickets_actions
        with Session(engine) as session:
            t_del = session.get(Ticket, tid)
            session.delete(t_del)
            session.commit()
            crees_tickets.remove(tid)
            nb_rest = len(session.exec(select(FuiteTicketAction).where(FuiteTicketAction.ticket_id == tid)).all())
            show("suppression ticket -> ON DELETE CASCADE", nb_rest == 0, f"rest={nb_rest}")

    finally:
        with Session(engine) as session:
            for pid in crees_props:
                p = session.get(FuiteProposition, pid)
                if p:
                    session.delete(p)
            for tid_c in crees_tickets:
                t_c = session.get(Ticket, tid_c)
                if t_c:
                    session.delete(t_c)
            for uname in crees_comptes:
                acc = session.exec(select(Account).where(Account.username == uname)).first()
                if acc:
                    session.exec(delete(AccountScope).where(AccountScope.account_id == acc.id))
                    session.delete(acc)
            if sal_id is not None:
                u = session.get(User, sal_id)
                if u:
                    session.delete(u)
            for eid in crees_entites:
                e = session.get(Entite, eid)
                if e:
                    session.delete(e)
            session.commit()

    print(f"RESULTAT: {fails} echec(s)")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
