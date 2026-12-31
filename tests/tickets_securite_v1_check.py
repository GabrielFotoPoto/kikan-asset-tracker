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

"""Dossier et qualification des tickets de securite par l'API /v1 (lot 1c-tickets-securite : 3 routes).

Couvre :
- GET /v1/tickets/{reference}/securite (droit dedie tickets_securite_lecture, lecture tracee, minimisation RGPD :
  aucun qualifie_par_account_id ni escalade_par_account_id expose) ;
- POST /v1/tickets/{reference}/securite/niveau (droit dedie tickets_securite_ecriture, 0c, escalade, qualification,
  transitions interdites 409, retrogradation refusee tant que violation_donnees_potentielle=True 409) ;
- PUT /v1/tickets/{reference}/securite (droit dedie tickets_securite_ecriture, 0c, suivi 72h violation de donnees,
  422 sans date_decouverte_violation, 404 si aucun dossier de securite) ;
- securite : droits par role (informatique autorise, rh refuse 403 meme si le jeton porte les droits) et par type de
  jeton (outil autorise en lecture, refuse 403 en ecriture meme avec dry_run=true ; assistant sans dry_run=true -> 403) ;
- perimetre : 404 identique pour un ticket hors perimetre et un ticket inexistant (GET, PUT, POST) ;
- concurrence et integrite 0c : changement d'etat entre la simulation et le clic (TOCTOU -> 409 situation_modifiee),
  rejeu du clic -> 409, journal d'audit sans nom ni contenu libre (cause_racine et actions_correctives absents de l'audit).
- DELETE /v1/tickets/{reference}/securite/suspicion (ecarter une suspicion, droit tickets_securite_ecriture, 0c) : refus de
  droits (403 sans carte), 404 hors perimetre, carte exacte, clic trace et scelle, 409 si la suspicion a deja ete ecartee.

Donnees fictives ZZ1CS* uniquement, nettoyees en fin d'execution. Ce fichier reste en ASCII.
"""
from datetime import datetime, timezone
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, "/app")

from sqlmodel import Session, select  # noqa: E402

from app.db import engine  # noqa: E402
from app.models import (Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, AuditLog,  # noqa: E402
                        Confirmation, Entite, Ticket, TicketComment, TicketSecurityDetail, User)

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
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


def poser_suspicion(ticket_id, valeur):
    """La suspicion ne se pose que par le canal e-mail : les tickets fictifs la recoivent directement en base."""
    with Session(engine) as s:
        ticket = s.get(Ticket, ticket_id)
        ticket.suspicion_securite = valeur
        s.add(ticket)
        s.commit()


def suspicion_en_base(ticket_id):
    with Session(engine) as s:
        ticket = s.get(Ticket, ticket_id)
        return ticket.suspicion_securite, ticket.niveau_securite


def nb_cartes(*token_ids):
    with Session(engine) as s:
        return len(s.exec(select(Confirmation).where(Confirmation.token_id.in_(token_ids))).all())


def traces(reference, action):
    with Session(engine) as s:
        return s.exec(select(AuditLog).where(AuditLog.target == reference, AuditLog.action == action)).all()


def ecarter(reference, suffixe="?dry_run=true", **qui):
    return call("DELETE", f"/v1/tickets/{reference}/securite/suspicion{suffixe}", **qui)


def verifier_suspicion(adm, it_a_cookie, usr_a, usr_b, jetons):
    """Ecarter une suspicion par /v1 (DELETE /v1/tickets/{reference}/securite/suspicion), sous carte."""
    def ouvrir(titre, user, suspicion):
        s, ticket = call("POST", "/tickets", {"nature_code": "autre", "titre": "ZZ1CS " + titre,
                                              "description": "ZZ1CS Description confidentielle",
                                              "criticite": "moyenne", "user_id": user["id"]}, cookie=adm)
        assert s == 201, (s, ticket)
        poser_suspicion(ticket["id"], suspicion)
        return ticket

    t1, t2 = ouvrir("Suspicion A1", usr_a, "phishing"), ouvrir("Suspicion A2", usr_a, "vol")
    t_b = ouvrir("Suspicion B", usr_b, "phishing")
    ref1, ref2 = t1["reference"], t2["reference"]
    asst, asst_a = jetons["asst"], jetons["asst_a"]
    ia_a = {"bearer": asst_a["jeton"], "delegation": asst_a["dlg_it"]}
    ia_rh = {"bearer": asst["jeton"], "delegation": asst["dlg_rh"]}
    avant = nb_cartes(asst["id"], asst_a["id"])

    # --- 8a. Droits : sans le droit, 403 identique que le ticket existe ou non ; jamais de carte ---
    refus = {
        "outil sans droit securite": ecarter(ref1, bearer=jetons["outil_std"]),
        "outil en lecture securite": ecarter(ref1, bearer=jetons["outil_sec"]),
        "delegant rh": ecarter(ref1, **ia_rh),
    }
    for nom, (s, b) in refus.items():
        show("Suspicion : 403 - " + nom, s == 403, (s, b))
    show("Suspicion : le 403 du delegant rh ne dit pas si le ticket existe",
         refus["delegant rh"] == ecarter("TKT-1999-9999", **ia_rh), refus["delegant rh"])
    s, b = ecarter(ref1, suffixe="", **ia_a)
    show("Suspicion : assistant sans dry_run=true -> 403 confirmation_requise",
         s == 403 and "confirmation_requise" in str(b), (s, b))

    # --- 8b. Perimetre : 404 identique a un ticket inexistant ---
    hors, inexistant = ecarter(t_b["reference"], **ia_a), ecarter("TKT-1999-9999", **ia_a)
    show("Suspicion : ticket hors perimetre -> 404 identique a un ticket inexistant",
         hors[0] == 404 and hors == inexistant, (hors, inexistant))
    show("Suspicion : aucune carte apres les refus, rien d'ecrit",
         nb_cartes(asst["id"], asst_a["id"]) == avant and suspicion_en_base(t1["id"])[0] == "phishing"
         and suspicion_en_base(t_b["id"])[0] == "phishing")

    # --- 8c. Simulation : une carte, rien d'ecrit ; la carte dit exactement ce qui sera ecrit ---
    s, sim = ecarter(ref1, **ia_a)
    conf = ((sim or {}).get("confirmation") or {}).get("id") if s == 200 else None
    show("Suspicion : simulation -> carte creee, rien d'ecrit",
         s == 200 and sim["simulation"] is True and sim["resultat"] == "modifie" and conf
         and sim["suspicion_precedente"] == "phishing" and sim["suspicion_securite"] == "ecartee"
         and suspicion_en_base(t1["id"]) == ("phishing", "aucun") and not traces(ref1, "ticket_suspicion_effacee"), (s, sim))
    if not conf:
        return
    s, carte = call("GET", "/confirmations/" + conf, cookie=it_a_cookie)
    recap = {ligne["champ"]: ligne["valeur"] for ligne in (carte.get("recapitulatif") or [])} if s == 200 else {}
    show("Suspicion : la carte montre la reference, la suspicion actuelle et la valeur ecrite",
         carte.get("operation") == "ticket_securite_suspicion.ecarter"
         and recap == {"reference": ref1, "suspicion_precedente": "phishing", "suspicion_securite": "ecartee"}, (s, recap))
    s, autre = call("POST", f"/confirmations/{conf}/valider", {"empreinte": carte["empreinte"]}, cookie=jetons["rh_cookie"])
    show("Suspicion : un autre compte ne valide pas la carte, rien d'ecrit",
         s in (403, 404) and suspicion_en_base(t1["id"])[0] == "phishing", (s, autre))

    # --- 8d. Validation : suspicion ecartee, niveau inchange, traces scellees ---
    s, val = valider_confirmation(it_a_cookie, conf)
    effacees, clics = traces(ref1, "ticket_suspicion_effacee"), traces(ref1, "api_ticket_securite_suspicion")
    show("Suspicion : clic -> ecartee, niveau de securite inchange",
         s == 200 and val["statut"] == "validee" and suspicion_en_base(t1["id"]) == ("ecartee", "aucun"), (s, val))
    show("Suspicion : demande et validation tracees et scellees, sans texte du ticket",
         len(traces(ref1, "api_ticket_securite_suspicion_simulation")) == 1 and len(effacees) == 1 and len(clics) == 1
         and effacees[0].detail.startswith("suspicion=phishing->ecartee") and effacees[0].chaine_empreinte
         and effacees[0].confirme_par == "zz1cs_it_a"
         and clics[0].confirme_par == "zz1cs_it_a" and clics[0].chaine_empreinte
         and "Description" not in (clics[0].detail or "") and "Suspicion A1" not in (clics[0].detail or ""),
         [(t.action, t.detail, t.confirme_par) for t in effacees + clics])
    s, _ = call("POST", f"/confirmations/{conf}/valider", {"empreinte": val["empreinte"]}, cookie=it_a_cookie)
    show("Suspicion : rejeu du clic -> 409", s == 409, s)
    avant = nb_cartes(asst["id"], asst_a["id"])
    s, rien = ecarter(ref1, **ia_a)
    show("Suspicion : plus rien a ecarter -> inchange, sans carte",
         s == 200 and rien["resultat"] == "inchange" and rien.get("confirmation") is None
         and nb_cartes(asst["id"], asst_a["id"]) == avant, (s, rien))

    # --- 8e. Suspicion ecartee a l'ecran entre la carte et le clic -> 409, rien d'ecrit ---
    s, sim2 = ecarter(ref2, **ia_a)
    conf2 = sim2["confirmation"]["id"]
    s, _ = call("DELETE", f"/tickets/{t2['id']}/securite/suspicion", cookie=adm)
    assert s == 200, s
    s, clic = valider_confirmation(it_a_cookie, conf2)
    _, etat = call("GET", f"/v1/confirmations/{conf2}", **ia_a)
    show("Suspicion : deja ecartee avant le clic -> 409 situation_modifiee, aucune seconde trace",
         s == 409 and etat["statut"] == "annulee" and etat["motif"] == "situation_modifiee"
         and len(traces(ref2, "ticket_suspicion_effacee")) == 1
         and not traces(ref2, "api_ticket_securite_suspicion"), (s, clic, etat))


def cleanup():
    with Session(engine) as s:
        tok_ids = [t.id for t in s.exec(select(ApiToken).where(ApiToken.nom.like("ZZ1CS%"))).all()]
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
        tickets = s.exec(select(Ticket).where(Ticket.titre.like("ZZ1CS%"))).all()
        for t in tickets:
            sec = s.get(TicketSecurityDetail, t.id)
            if sec:
                s.delete(sec)
            for cm in s.exec(select(TicketComment).where(TicketComment.ticket_id == t.id)).all():
                s.delete(cm)
            s.flush()
            s.delete(t)
        for a in s.exec(select(Account).where(Account.username.like("zz1cs_%"))).all():
            for asc in s.exec(select(AccountScope).where(AccountScope.account_id == a.id)).all():
                s.delete(asc)
            s.flush()
            s.delete(a)
        for u in s.exec(select(User).where(User.matricule.like("ZZ1CS%"))).all():
            s.delete(u)
        s.flush()
        for e in s.exec(select(Entite).where(Entite.code.like("ZZ1CS%"))).all():
            s.delete(e)
        for al in s.exec(select(AuditLog).where(
            (AuditLog.actor.like("%ZZ1CS%")) | (AuditLog.actor.like("zz1cs_%")) | (AuditLog.detail.like("%zz1cs_%"))
        )).all():
            s.delete(al)
        s.commit()


def main():
    cleanup()
    try:
        adm = login(ADMIN, ADMIN_PW)
        assert adm, "connexion admin impossible"

        s, ent_a = call("POST", "/entites", {"nom": "ZZ1CS Entite A", "code": "ZZ1CSA"}, cookie=adm)
        assert s == 201, (s, ent_a)
        s, ent_b = call("POST", "/entites", {"nom": "ZZ1CS Entite B", "code": "ZZ1CSB"}, cookie=adm)
        assert s == 201, (s, ent_b)

        s, usr_a = call("POST", "/users", {
            "matricule": "ZZ1CSUA", "nom": "ZZ1CS_A", "prenom": "Alice",
            "email": "zz1cs.alice@example.invalid", "entite_id": ent_a["id"],
        }, cookie=adm)
        assert s == 201, (s, usr_a)
        s, usr_b = call("POST", "/users", {
            "matricule": "ZZ1CSUB", "nom": "ZZ1CS_B", "prenom": "Bruno",
            "email": "zz1cs.bruno@example.invalid", "entite_id": ent_b["id"],
        }, cookie=adm)
        assert s == 201, (s, usr_b)

        s, acc_rh = call("POST", "/auth/accounts",
                         {"username": "zz1cs_rh", "password": PW, "role": "rh"}, cookie=adm)
        assert s == 201, (s, acc_rh)
        rh_cookie = login("zz1cs_rh", PW)

        s, acc_it_a = call(
            "POST",
            "/auth/accounts",
            {"username": "zz1cs_it_a", "password": PW, "role": "informatique", "entite_ids": [ent_a["id"]]},
            cookie=adm,
        )
        assert s == 201, (s, acc_it_a)
        it_a_cookie = login("zz1cs_it_a", PW)

        # Creation de tickets de test (entite A et entite B via user_id)
        s, t_norm = call("POST", "/tickets", {
            "nature_code": "autre",
            "titre": "ZZ1CS Ticket normal A",
            "description": "ZZ1CS Description confidentielle A",
            "criticite": "moyenne",
            "user_id": usr_a["id"],
        }, cookie=adm)
        assert s == 201, (s, t_norm)
        ref_a = t_norm["reference"]

        s, t_hors = call("POST", "/tickets", {
            "nature_code": "message_suspect",
            "titre": "ZZ1CS Ticket securite B",
            "description": "ZZ1CS Description confidentielle B",
            "criticite": "haute",
            "signaler_securite": True,
            "user_id": usr_b["id"],
        }, cookie=adm)
        assert s == 201, (s, t_hors)
        ref_b = t_hors["reference"]

        # Jetons :
        # 1) outil avec tickets_lecture + tickets_ecriture seulement (sans droits securite)
        _, tok_outil_std = creer_jeton(
            adm, "ZZ1CS_OUTIL_STD", "zz1cs-std", ["tickets_lecture", "tickets_ecriture"]
        )
        # 2) outil avec tickets_securite_lecture (tickets_securite_ecriture est refuse a la creation d'un outil)
        _, tok_outil_sec = creer_jeton(
            adm, "ZZ1CS_OUTIL_SEC", "zz1cs-osec", ["tickets_securite_lecture"]
        )
        # 3) assistant complet (rh + informatique) avec tous les droits tickets et securite
        id_asst, tok_asst = creer_jeton(
            adm,
            "ZZ1CS_ASST",
            "zz1cs-asst",
            ["tickets_lecture", "tickets_securite_lecture", "tickets_securite_ecriture"],
            assistant=True,
            roles=["rh", "informatique"],
        )
        # 4) assistant limite a l'entite A
        id_asst_a, tok_asst_a = creer_jeton(
            adm,
            "ZZ1CS_ASST_A",
            "zz1cs-asst-a",
            ["tickets_lecture", "tickets_securite_lecture", "tickets_securite_ecriture"],
            assistant=True,
            roles=["informatique"],
            entites=[ent_a["id"]],
        )
        dlg_adm = creer_delegation(adm, id_asst)
        dlg_rh = creer_delegation(rh_cookie, id_asst)
        dlg_it_a = creer_delegation(it_a_cookie, id_asst_a)

        # --- 1. Droits dedies et controle des roles / types de jeton ---
        s_std_g, _ = call("GET", f"/v1/tickets/{ref_a}/securite", bearer=tok_outil_std)
        s_std_p, _ = call("POST", f"/v1/tickets/{ref_a}/securite/niveau?dry_run=true",
                          {"niveau_securite": "signale"}, bearer=tok_outil_std)
        s_std_u, _ = call("PUT", f"/v1/tickets/{ref_a}/securite?dry_run=true",
                          {"sous_categorie": "phishing"}, bearer=tok_outil_std)
        show("Jeton avec tickets_lecture/ecriture seuls -> 403 sur les 3 routes securite",
             s_std_g == 403 and s_std_p == 403 and s_std_u == 403, f"{s_std_g},{s_std_p},{s_std_u}")

        s_rh_me, me_rh = call("GET", "/v1/me", bearer=tok_asst, delegation=dlg_rh)
        show("Role RH : droits effectifs sans tickets_securite_*",
             s_rh_me == 200 and "tickets_securite_lecture" not in me_rh["droits"]
             and "tickets_securite_ecriture" not in me_rh["droits"], me_rh)
        s_rh_g, _ = call("GET", f"/v1/tickets/{ref_a}/securite", bearer=tok_asst, delegation=dlg_rh)
        s_rh_p, _ = call("POST", f"/v1/tickets/{ref_a}/securite/niveau?dry_run=true",
                         {"niveau_securite": "signale"}, bearer=tok_asst, delegation=dlg_rh)
        s_rh_u, _ = call("PUT", f"/v1/tickets/{ref_a}/securite?dry_run=true",
                         {"sous_categorie": "phishing"}, bearer=tok_asst, delegation=dlg_rh)
        show("Role RH -> 403 en lecture et en ecriture sur la securite des tickets",
             s_rh_g == 403 and s_rh_p == 403 and s_rh_u == 403, f"{s_rh_g},{s_rh_p},{s_rh_u}")

        s_out_p1, _ = call("POST", f"/v1/tickets/{ref_a}/securite/niveau",
                           {"niveau_securite": "signale"}, bearer=tok_outil_sec)
        s_out_p2, _ = call("POST", f"/v1/tickets/{ref_a}/securite/niveau?dry_run=true",
                           {"niveau_securite": "signale"}, bearer=tok_outil_sec)
        s_out_u1, _ = call("PUT", f"/v1/tickets/{ref_a}/securite",
                           {"sous_categorie": "phishing"}, bearer=tok_outil_sec)
        s_out_u2, _ = call("PUT", f"/v1/tickets/{ref_a}/securite?dry_run=true",
                           {"sous_categorie": "phishing"}, bearer=tok_outil_sec)
        show("Jeton outil -> 403 sur toute ecriture securite, meme avec dry_run=true",
             s_out_p1 == 403 and s_out_p2 == 403 and s_out_u1 == 403 and s_out_u2 == 403,
             f"{s_out_p1},{s_out_p2},{s_out_u1},{s_out_u2}")

        s_nodry_p, b_nodry_p = call("POST", f"/v1/tickets/{ref_a}/securite/niveau",
                                    {"niveau_securite": "signale"}, bearer=tok_asst, delegation=dlg_adm)
        s_nodry_u, b_nodry_u = call("PUT", f"/v1/tickets/{ref_a}/securite",
                                    {"sous_categorie": "phishing"}, bearer=tok_asst, delegation=dlg_adm)
        show("Assistant sans dry_run=true -> 403 confirmation_requise",
             s_nodry_p == 403 and s_nodry_u == 403 and "confirmation_requise" in str(b_nodry_p),
             f"{s_nodry_p},{s_nodry_u}")

        # --- 2. Perimetre : 404 hors perimetre identique a un ticket inexistant ---
        s_inex_g, b_inex_g = call("GET", "/v1/tickets/TKT-1999-9999/securite",
                                  bearer=tok_asst_a, delegation=dlg_it_a)
        s_hors_g, b_hors_g = call("GET", f"/v1/tickets/{ref_b}/securite",
                                  bearer=tok_asst_a, delegation=dlg_it_a)
        s_inex_p, b_inex_p = call("POST", "/v1/tickets/TKT-1999-9999/securite/niveau?dry_run=true",
                                  {"niveau_securite": "incident"}, bearer=tok_asst_a, delegation=dlg_it_a)
        s_hors_p, b_hors_p = call("POST", f"/v1/tickets/{ref_b}/securite/niveau?dry_run=true",
                                  {"niveau_securite": "incident"}, bearer=tok_asst_a, delegation=dlg_it_a)
        s_inex_u, b_inex_u = call("PUT", "/v1/tickets/TKT-1999-9999/securite?dry_run=true",
                                  {"sous_categorie": "phishing"}, bearer=tok_asst_a, delegation=dlg_it_a)
        s_hors_u, b_hors_u = call("PUT", f"/v1/tickets/{ref_b}/securite?dry_run=true",
                                  {"sous_categorie": "phishing"}, bearer=tok_asst_a, delegation=dlg_it_a)
        show("Ticket hors perimetre -> 404 identique a un ticket inexistant (GET, POST, PUT)",
             s_inex_g == 404 and s_hors_g == 404 and b_inex_g == b_hors_g
             and s_inex_p == 404 and s_hors_p == 404 and b_inex_p == b_hors_p
             and s_inex_u == 404 and s_hors_u == 404 and b_inex_u == b_hors_u,
             f"{b_hors_g} / {b_hors_p} / {b_hors_u}")

        # --- 3. Lecture initiale et absence de dossier avant signalement ---
        s_g0, b_g0 = call("GET", f"/v1/tickets/{ref_a}/securite", bearer=tok_outil_sec)
        show("GET /securite sur ticket normal : niveau=aucun, dossier_present=False",
             s_g0 == 200 and b_g0["niveau_securite"] == "aucun" and b_g0["dossier_present"] is False
             and "qualifie_par_account_id" not in b_g0 and "escalade_par_account_id" not in b_g0, b_g0)

        s_u_nodossier, _ = call("PUT", f"/v1/tickets/{ref_a}/securite?dry_run=true",
                                {"sous_categorie": "phishing"}, bearer=tok_asst_a, delegation=dlg_it_a)
        show("PUT /securite sur ticket sans dossier -> 404", s_u_nodossier == 404, s_u_nodossier)

        # --- 4. Qualification (0c) : aucun -> signale -> incident, rejeu (409), transitions ---
        s_sim1, b_sim1 = call("POST", f"/v1/tickets/{ref_a}/securite/niveau?dry_run=true",
                              {"niveau_securite": "signale", "sous_categorie": "phishing"},
                              bearer=tok_asst_a, delegation=dlg_it_a)
        conf1 = (b_sim1 or {}).get("confirmation", {}).get("id")
        # Tant que non clique, le niveau en base reste 'aucun'
        _, b_avant_clic = call("GET", f"/v1/tickets/{ref_a}/securite", bearer=tok_outil_sec)
        show("Simulation POST /securite/niveau : n'ecrit rien avant le clic humain",
             s_sim1 == 200 and b_sim1["simulation"] is True and b_sim1["id"] is None
             and conf1 and b_avant_clic["niveau_securite"] == "aucun", b_sim1)

        s_val1, b_val1 = valider_confirmation(it_a_cookie, conf1)
        _, b_apres_clic1 = call("GET", f"/v1/tickets/{ref_a}/securite", bearer=tok_asst_a, delegation=dlg_it_a)
        show("Clic humain valide aucun -> signale et cree le dossier de securite",
             s_val1 == 200 and b_val1["statut"] == "validee"
             and b_apres_clic1["niveau_securite"] == "signale"
             and b_apres_clic1["dossier_present"] is True
             and b_apres_clic1["signale_par"] == "informatique"
             and b_apres_clic1["sous_categorie"] == "phishing", b_apres_clic1)

        # Rejeu du meme clic -> 409
        s_rejeu1, _ = call("POST", f"/confirmations/{conf1}/valider",
                           {"empreinte": b_val1["empreinte"]}, cookie=it_a_cookie)
        show("Rejeu du clic sur une confirmation deja validee -> 409", s_rejeu1 == 409, s_rejeu1)

        # Retour a 'aucun' interdit -> 409
        s_ret_aucun, _ = call("POST", f"/v1/tickets/{ref_a}/securite/niveau?dry_run=true",
                              {"niveau_securite": "aucun"}, bearer=tok_asst_a, delegation=dlg_it_a)
        show("Retour a 'aucun' interdit -> 409", s_ret_aucun == 409, s_ret_aucun)

        # Escalade signale -> incident
        s_sim2, b_sim2 = call("POST", f"/v1/tickets/{ref_a}/securite/niveau?dry_run=true",
                              {"niveau_securite": "incident", "sous_categorie": "acces_non_autorise"},
                              bearer=tok_asst_a, delegation=dlg_it_a)
        conf2 = b_sim2["confirmation"]["id"]
        s_val2, _ = valider_confirmation(it_a_cookie, conf2)
        _, b_inc = call("GET", f"/v1/tickets/{ref_a}/securite", bearer=tok_outil_sec)
        show("Escalade signale -> incident : qualifie_le, qualification_sec et escalade_le renseignes, sans account_id",
             s_val2 == 200 and b_inc["niveau_securite"] == "incident"
             and b_inc["qualifie_le"] is not None and b_inc["qualification_sec"] is not None
             and b_inc["escalade_le"] is not None
             and b_inc["sous_categorie"] == "acces_non_autorise"
             and "qualifie_par_account_id" not in b_inc and "escalade_par_account_id" not in b_inc, b_inc)

        # --- 5. Instruction du dossier de securite (PUT /securite, 0c) ---
        s_v_422, _ = call("PUT", f"/v1/tickets/{ref_a}/securite?dry_run=true",
                          {"violation_donnees_potentielle": True}, bearer=tok_asst_a, delegation=dlg_it_a)
        show("PUT /securite : violation_donnees_potentielle sans date_decouverte_violation -> 422",
             s_v_422 == 422, s_v_422)

        now_iso = datetime.now(timezone.utc).replace(tzinfo=None).replace(microsecond=0).isoformat()
        secret_cause = "ZZ1CS_CAUSE_CONFIDENTIELLE_NE_PAS_JOURNALISER"
        secret_action = "ZZ1CS_ACTION_CONFIDENTIELLE_NE_PAS_JOURNALISER"
        s_sim_u, b_sim_u = call("PUT", f"/v1/tickets/{ref_a}/securite?dry_run=true", {
            "violation_donnees_potentielle": True,
            "date_decouverte_violation": now_iso,
            "cause_racine": secret_cause,
            "actions_correctives": secret_action,
        }, bearer=tok_asst_a, delegation=dlg_it_a)
        conf_u = b_sim_u["confirmation"]["id"]
        s_val_u, b_val_u = valider_confirmation(it_a_cookie, conf_u)
        _, b_dos = call("GET", f"/v1/tickets/{ref_a}/securite", bearer=tok_outil_sec)
        show("PUT /securite valide (0c) : violation cochee, CNIL a_evaluer par defaut, cause et actions enregistrees",
             s_val_u == 200 and b_dos["violation_donnees_potentielle"] is True
             and b_dos["notification_cnil_requise"] == "a_evaluer"
             and b_dos["cause_racine"] == secret_cause
             and b_dos["actions_correctives"] == secret_action, b_dos)

        # Rejeu du clic sur PUT /securite -> 409
        s_rejeu_u, _ = call("POST", f"/confirmations/{conf_u}/valider",
                            {"empreinte": b_val_u["empreinte"]}, cookie=it_a_cookie)
        show("Rejeu du clic sur PUT /securite -> 409", s_rejeu_u == 409, s_rejeu_u)

        # Retrogradation refusee tant que violation_donnees_potentielle est cochee -> 409
        s_retro_409, _ = call("POST", f"/v1/tickets/{ref_a}/securite/niveau?dry_run=true",
                              {"niveau_securite": "sans_suite"}, bearer=tok_asst_a, delegation=dlg_it_a)
        show("Retrogradation incident -> sans_suite refusee tant que violation cochee (409)",
             s_retro_409 == 409, s_retro_409)

        # --- 6. Concurrence TOCTOU : changement d'etat entre simulation et clic -> 409 situation_modifiee ---
        # a) Sur PUT /securite : on simule une mise a jour, puis l'ecran modifie le dossier avant le clic
        s_toctou_u, b_toctou_u = call("PUT", f"/v1/tickets/{ref_a}/securite?dry_run=true", {
            "notification_cnil_requise": "non",
        }, bearer=tok_asst_a, delegation=dlg_it_a)
        conf_toctou_u = b_toctou_u["confirmation"]["id"]
        s_ecran, _ = call("PUT", f"/tickets/{t_norm['id']}/securite", {
            "cause_racine": "ZZ1CS Modifie concurremment a l'ecran",
        }, cookie=adm)
        assert s_ecran == 200
        s_clic_toctou_u, b_clic_toctou_u = valider_confirmation(it_a_cookie, conf_toctou_u)
        _, st_conf_u = call("GET", f"/v1/confirmations/{conf_toctou_u}", bearer=tok_asst_a, delegation=dlg_it_a)
        show("TOCTOU sur PUT /securite : modification concurrente avant clic -> 409 situation_modifiee",
             s_clic_toctou_u == 409 and st_conf_u["statut"] == "annulee"
             and st_conf_u["motif"] == "situation_modifiee", (b_clic_toctou_u, st_conf_u))

        # Decocher la violation a l'ecran pour tester TOCTOU sur POST /securite/niveau
        s_decoche, _ = call("PUT", f"/tickets/{t_norm['id']}/securite", {
            "violation_donnees_potentielle": False,
            "notification_cnil_requise": "non",
        }, cookie=adm)
        assert s_decoche == 200

        # b) Sur POST /securite/niveau : on simule incident -> signale, puis l'ecran passe en sans_suite avant le clic
        s_toctou_p, b_toctou_p = call("POST", f"/v1/tickets/{ref_a}/securite/niveau?dry_run=true", {
            "niveau_securite": "signale",
        }, bearer=tok_asst_a, delegation=dlg_it_a)
        conf_toctou_p = b_toctou_p["confirmation"]["id"]
        s_ecran_niv, _ = call("POST", f"/tickets/{t_norm['id']}/securite/niveau", {
            "niveau_securite": "sans_suite",
        }, cookie=adm)
        assert s_ecran_niv == 200
        s_clic_toctou_p, b_clic_toctou_p = valider_confirmation(it_a_cookie, conf_toctou_p)
        _, st_conf_p = call("GET", f"/v1/confirmations/{conf_toctou_p}", bearer=tok_asst_a, delegation=dlg_it_a)
        show("TOCTOU sur POST /securite/niveau : changement de niveau avant clic -> 409 situation_modifiee",
             s_clic_toctou_p == 409 and st_conf_p["statut"] == "annulee"
             and st_conf_p["motif"] == "situation_modifiee", (b_clic_toctou_p, st_conf_p))

        verifier_suspicion(adm, it_a_cookie, usr_a, usr_b, {
            "outil_std": tok_outil_std, "outil_sec": tok_outil_sec, "rh_cookie": rh_cookie,
            "asst": {"id": id_asst, "jeton": tok_asst, "dlg_rh": dlg_rh},
            "asst_a": {"id": id_asst_a, "jeton": tok_asst_a, "dlg_it": dlg_it_a}})

        # --- 7. Journal d'audit : actions tracees sur la reference du ticket, jamais de contenu libre ---
        with Session(engine) as s:
            logs = s.exec(select(AuditLog).where(AuditLog.target == ref_a)).all()
            actions = {al.action for al in logs}
            details = " | ".join((al.detail or "") for al in logs)
            show("Audit : lecture, simulations et clics traces sur la reference du ticket",
                 {"api_ticket_securite_lecture", "api_ticket_securite_niveau_simulation",
                  "api_ticket_securite_niveau", "api_ticket_securite_maj_simulation",
                  "api_ticket_securite_maj"} <= actions, sorted(actions))
            show("Audit RGPD : ni cause_racine ni actions_correctives n'apparaissent dans le journal",
                 secret_cause not in details and secret_action not in details, details)

    finally:
        cleanup()

    if fails:
        print(f"ECHEC : {fails} test(s) en echec")
        sys.exit(1)
    print("OK : tickets_securite_v1_check")


if __name__ == "__main__":
    main()
