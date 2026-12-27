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

"""Parametrage et catalogues par l'API /v1 (lot 1a, partie 1 : 26 routes).

Couvre :
- GET /v1/materiel/catalogue/{marques,modeles} (assets_lecture, filtre portee) ;
- POST/PUT/DELETE /v1/applications (parametrage_ecriture / parametrage_suppression, 0c) ;
- POST/PUT /v1/tickets/natures et GET/PUT /v1/parametres/tickets ;
- POST/PUT/DELETE /v1/parametres/{types,services,categories-besoin} et PUT .../gammes (dont renommage cascade) ;
- GET/POST /v1/parametres/{marques,modeles} et fusions irreversibles (parametrage_fusion, 0c) ;
- GET/PUT/DELETE /v1/parametres/couts ;
- securite : jeton outil refuse (403) sur toute ecriture de parametrage, RH refuse (403), portee limitee refusee (403),
  droit manquant refuse (403), simulation sans ecriture, carte + clic 0c + TOCTOU situation_modifiee + relecture
  GET /v1/confirmations/{id} + audit.

Donnees fictives ZZ1A* uniquement, nettoyees en fin d'execution. Ce fichier reste en ASCII.
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, "/app")

from sqlalchemy import text  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.db import engine  # noqa: E402
from app.models import (Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, Application, Asset,  # noqa: E402
                        AssetType, AuditLog, BesoinCategorie, Confirmation, CoutRemplacement, Entite, Service,
                        Setting, TicketNature)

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
    req = urllib.request.Request(B + path, data=json.dumps(payload).encode() if payload is not None else None, method=method,
                                 headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=60)
        status, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read()
    try:
        return status, json.loads(body) if body else None
    except ValueError:
        return status, body


def login(user, pw):
    s, b = call("POST", "/auth/login", {"username": user, "password": pw})
    return b["access_token"] if s == 200 else None


def creer_jeton(adm_cookie, nom, source, droits, *, assistant=False, roles=None, entites=None):
    payload = {"nom": nom, "source": source, "droits": droits, "duree_jours": 30, "mode_strict": True,
               "usage": "assistant" if assistant else "outil",
               "portee_globale": entites is None}
    if assistant:
        payload["roles_delegants"] = roles or ["informatique", "rh"]
    if entites is not None:
        payload["entites"] = entites
    s, b = call("POST", "/integrations/tokens", payload, cookie=adm_cookie)
    assert s == 201, f"creation jeton {nom} echouee: {s} {b}"
    return b["id"], b["jeton"]


def creer_delegation(cookie, token_id):
    s, b = call("POST", "/delegations", {"token_id": token_id}, cookie=cookie)
    assert s == 201, f"delegation echouee: {s} {b}"
    return b["id"], b["delegation"]


def valider_conf(adm_cookie, conf_id, bearer, deleg):
    sc, carte = call("GET", f"/confirmations/{conf_id}", cookie=adm_cookie)
    assert sc == 200 and carte["statut"] == "en_attente", f"carte {conf_id}: {sc} {carte}"
    sv, val = call("POST", f"/confirmations/{conf_id}/valider", {"empreinte": carte["empreinte"]}, cookie=adm_cookie)
    assert sv == 200 and val["statut"] == "validee", f"valider {conf_id}: {sv} {val}"
    sr, relu = call("GET", f"/v1/confirmations/{conf_id}", bearer=bearer, delegation=deleg)
    assert sr == 200 and relu["statut"] == "validee", f"relire {conf_id}: {sr} {relu}"
    return val, relu


def _en_parallele(appels):
    barriere = threading.Barrier(len(appels))
    resultats = [None] * len(appels)

    def lancer(rang, appel):
        barriere.wait()
        resultats[rang] = appel()

    fils = [threading.Thread(target=lancer, args=(rang, appel)) for rang, appel in enumerate(appels)]
    for fil in fils:
        fil.start()
    for fil in fils:
        fil.join()
    return resultats


def _dernier_audit_id():
    with Session(engine) as s:
        dernier = s.exec(select(AuditLog).order_by(AuditLog.id.desc())).first()
        return dernier.id if dernier else 0


def _transitions_durees(action, cle, id_min):
    with Session(engine) as s:
        traces = s.exec(select(AuditLog).where(AuditLog.action == action, AuditLog.id > id_min)
                        .order_by(AuditLog.id)).all()
    transitions = []
    for trace in traces:
        for morceau in (trace.detail or "").split(" ; "):
            if morceau.startswith(cle + "=") and "->" in morceau:
                avant, apres = morceau.split("=", 1)[1].split("->", 1)
                transitions.append((int(avant), int(apres)))
    return transitions


def _cle_absente_409(chemin, corps, cle, valeur, cookie):
    resultat = {}
    with Session(engine) as sdb:
        sdb.add(Setting(key=cle, value=valeur))
        sdb.flush()
        pid_bloquant = sdb.execute(text("SELECT pg_backend_pid()")).scalar()
        fil = threading.Thread(target=lambda: resultat.update(
            r=call("PUT", chemin, corps, cookie=cookie)))
        fil.start()
        limite = time.time() + 10
        bloque = False
        while time.time() < limite:
            with engine.connect() as conn:
                n = conn.execute(text(
                    "select count(*) from pg_stat_activity where datname = current_database() "
                    "and state = 'active' and wait_event_type = 'Lock' "
                    "and query ilike '%setting%' "
                    "and :pid_bloquant = ANY(pg_blocking_pids(pid))"),
                    {"pid_bloquant": pid_bloquant}).scalar_one()
            if n:
                bloque = True
                break
            time.sleep(0.05)
        sdb.commit()
        fil.join(timeout=20)
    return resultat.get("r"), bloque, not fil.is_alive()


def nettoyer():
    with Session(engine) as s:
        for obj in s.exec(select(CoutRemplacement).where(CoutRemplacement.type.like("ZZ1A%"))).all():
            s.delete(obj)
        for obj in s.exec(select(Asset).where(Asset.numero_serie.like("ZZ1A%"))).all():
            s.delete(obj)
        for obj in s.exec(select(Application).where(Application.nom.like("ZZ1A%"))).all():
            s.delete(obj)
        for obj in s.exec(select(TicketNature).where(TicketNature.code.like("zz1a%"))).all():
            s.delete(obj)
        for model in (AssetType, Service, BesoinCategorie):
            for obj in s.exec(select(model).where(model.nom.like("ZZ1A%"))).all():
                s.delete(obj)
        s.flush()
        tok_ids = [t.id for t in s.exec(select(ApiToken).where(ApiToken.nom.like("ZZ1A%"))).all()]
        if tok_ids:
            for c in s.exec(select(Confirmation).where(Confirmation.token_id.in_(tok_ids))).all():
                s.delete(c)
            s.flush()
            for d in s.exec(select(ApiDelegation).where(ApiDelegation.token_id.in_(tok_ids))).all():
                s.delete(d)
            s.flush()
            for ts in s.exec(select(ApiTokenScope).where(ApiTokenScope.token_id.in_(tok_ids))).all():
                s.delete(ts)
            s.flush()
            for obj in s.exec(select(ApiToken).where(ApiToken.id.in_(tok_ids))).all():
                s.delete(obj)
            s.flush()
        acc_ids = [a.id for a in s.exec(select(Account).where(Account.username.like("sec_1a_%"))).all()]
        if acc_ids:
            for asc in s.exec(select(AccountScope).where(AccountScope.account_id.in_(acc_ids))).all():
                s.delete(asc)
            s.flush()
            for obj in s.exec(select(Account).where(Account.id.in_(acc_ids))).all():
                s.delete(obj)
            s.flush()
        for obj in s.exec(select(Entite).where(Entite.code.like("ZZ1A%"))).all():
            s.delete(obj)
        s.commit()


def main():
    nettoyer()
    adm_cookie = login(ADMIN, ADMIN_PW)
    assert adm_cookie, "login admin echoue"

    # Sauvegarde des parametres tickets initiaux pour les restaurer en fin de test
    s0, params_init = call("GET", "/parametres/tickets", cookie=adm_cookie)
    assert s0 == 200, f"lecture parametres tickets initiaux: {s0}"

    # Entite et compte RH fictifs
    se, ent = call("POST", "/entites", {"nom": "ZZ1A Entite", "code": "ZZ1A_ENT"}, cookie=adm_cookie)
    assert se in (200, 201), f"entite: {se} {ent}"
    ent_id = ent["id"]

    srh, _ = call("POST", "/auth/accounts", {"username": "sec_1a_rh", "password": PW, "role": "rh", "entite_ids": [ent_id]},
                  cookie=adm_cookie)
    assert srh in (200, 201), f"compte rh: {srh}"
    rh_cookie = login("sec_1a_rh", PW)
    assert rh_cookie, "login rh echoue"

    # Jetons : outil global, assistant global, assistant portee limitee, lecture seule
    droits_outil = ["assets_lecture", "applications_lecture", "tickets_lecture", "referentiels_lecture",
                    "parametrage_lecture"]
    tous_droits = droits_outil + ["parametrage_ecriture", "parametrage_suppression", "parametrage_fusion"]
    _, tok_outil = creer_jeton(adm_cookie, "ZZ1A_Outil", "zz1a_outil", droits_outil, assistant=False)
    id_ass, tok_ass = creer_jeton(adm_cookie, "ZZ1A_Ass", "zz1a_ass", tous_droits, assistant=True, roles=["informatique", "rh"])
    id_lim, tok_lim = creer_jeton(adm_cookie, "ZZ1A_AssLim", "zz1a_lim", tous_droits, assistant=True,
                                  roles=["informatique"], entites=[ent_id])
    _, tok_ro = creer_jeton(adm_cookie, "ZZ1A_RO", "zz1a_ro", ["parametrage_lecture"], assistant=False)

    _, deleg_it = creer_delegation(adm_cookie, id_ass)
    _, deleg_rh = creer_delegation(rh_cookie, id_ass)
    _, deleg_lim = creer_delegation(adm_cookie, id_lim)

    # Materiels fictifs pour le catalogue et la fusion
    with Session(engine) as s:
        a1 = Asset(type="Ordinateur portable", marque="ZZ1A_BR_OLD", modele="ZZ1A_M_OLD", numero_serie="ZZ1A-SN-1",
                   entite_id=ent_id)
        a2 = Asset(type="Ordinateur portable", marque="ZZ1A_BR_NEW", modele="ZZ1A_M_NEW", numero_serie="ZZ1A-SN-2",
                   entite_id=None)
        s.add(a1)
        s.add(a2)
        s.commit()

    # 1. Catalogue materiel lecture (assets_lecture, filtre portee)
    s, marques_glob = call("GET", "/v1/materiel/catalogue/marques", bearer=tok_outil)
    show("GET catalogue marques (global)", s == 200 and "ZZ1A_BR_OLD" in marques_glob and "ZZ1A_BR_NEW" in marques_glob, marques_glob)
    s, marques_lim = call("GET", "/v1/materiel/catalogue/marques", bearer=tok_lim, delegation=deleg_lim)
    show("GET catalogue marques (portee limitee filtre)", s == 200 and "ZZ1A_BR_OLD" in marques_lim and "ZZ1A_BR_NEW" not in marques_lim, marques_lim)
    s, modeles = call("GET", "/v1/materiel/catalogue/modeles?marque=ZZ1A_BR_OLD", bearer=tok_outil)
    show("GET catalogue modeles filtre marque", s == 200 and modeles == ["ZZ1A_M_OLD"], modeles)
    s, _ = call("GET", "/v1/materiel/catalogue/marques", bearer=tok_ro)
    show("GET catalogue marques sans assets_lecture -> 403", s == 403, s)

    # 2. Lectures parametrage global (parametrage_lecture + portee globale)
    s, p_t = call("GET", "/v1/parametres/tickets", bearer=tok_ro)
    show("GET parametres tickets (outil parametrage_lecture global)", s == 200 and "cloture_auto_jours" in p_t, p_t)
    s, _ = call("GET", "/v1/parametres/tickets", bearer=tok_lim, delegation=deleg_lim)
    show("GET parametres tickets (portee limitee) -> 403", s == 403, s)
    s, _ = call("GET", "/v1/parametres/tickets", bearer=tok_ass, delegation=deleg_rh)
    show("GET parametres tickets (assistant RH) -> 403", s == 403, s)
    s, mq = call("GET", "/v1/parametres/marques", bearer=tok_ro)
    show("GET parametres marques", s == 200 and any(r["nom"] == "ZZ1A_BR_OLD" for r in mq), mq)
    s, md = call("GET", "/v1/parametres/modeles?marque=ZZ1A_BR_OLD", bearer=tok_ro)
    show("GET parametres modeles", s == 200 and any(r["nom"] == "ZZ1A_M_OLD" for r in md), md)
    s, ct = call("GET", "/v1/parametres/couts", bearer=tok_ro)
    show("GET parametres couts", s == 200 and isinstance(ct, list), ct)

    # 3. Securite ecritures : outil=403 (y compris dry_run), RH=403, portee limitee=403, assistant sans dry_run=403
    s, _ = call("POST", "/v1/applications", {"nom": "ZZ1A App Outil"}, bearer=tok_outil)
    show("POST /v1/applications outil -> 403", s == 403, s)
    s, _ = call("POST", "/v1/applications?dry_run=true", {"nom": "ZZ1A App Outil DR"}, bearer=tok_outil)
    show("POST /v1/applications outil avec dry_run -> 403", s == 403, s)
    s, _ = call("POST", "/v1/applications?dry_run=true", {"nom": "ZZ1A App RH"}, bearer=tok_ass, delegation=deleg_rh)
    show("POST /v1/applications assistant RH -> 403", s == 403, s)
    s, _ = call("POST", "/v1/applications?dry_run=true", {"nom": "ZZ1A App Lim"}, bearer=tok_lim, delegation=deleg_lim)
    show("POST /v1/applications portee limitee -> 403", s == 403, s)
    s, _ = call("POST", "/v1/applications", {"nom": "ZZ1A App Direct"}, bearer=tok_ass, delegation=deleg_it)
    show("POST /v1/applications assistant sans dry_run -> 403", s == 403, s)

    # 3b. 404 sur identifiants inexistants
    s, _ = call("PUT", "/v1/applications/999999?dry_run=true", {"nom": "ZZ1A Ghost"}, bearer=tok_ass, delegation=deleg_it)
    show("PUT /v1/applications/999999 -> 404", s == 404, s)
    s, _ = call("DELETE", "/v1/applications/999999?dry_run=true", bearer=tok_ass, delegation=deleg_it)
    show("DELETE /v1/applications/999999 -> 404", s == 404, s)
    s, _ = call("PUT", "/v1/tickets/natures/999999?dry_run=true", {"libelle": "ZZ1A Ghost"}, bearer=tok_ass, delegation=deleg_it)
    show("PUT /v1/tickets/natures/999999 -> 404", s == 404, s)
    s, _ = call("DELETE", "/v1/parametres/types/999999?dry_run=true", bearer=tok_ass, delegation=deleg_it)
    show("DELETE /v1/parametres/types/999999 -> 404", s == 404, s)
    s, _ = call("DELETE", "/v1/parametres/couts/999999?dry_run=true", bearer=tok_ass, delegation=deleg_it)
    show("DELETE /v1/parametres/couts/999999 -> 404", s == 404, s)

    # 4. Applications CRUD via 0c + conservation des champs omis + carte avant/apres + 2000 car + rejeu 409
    desc_longue = "D" * 1200
    s, sim = call("POST", "/v1/applications?dry_run=true",
                  {"nom": "ZZ1A App 1", "description": desc_longue, "entite_code": "ZZ1A_ENT", "actif": False},
                  bearer=tok_ass, delegation=deleg_it)
    show("POST /v1/applications dry_run (desc 1200 car)", s == 200 and sim["id"] is None and "confirmation" in sim, sim)
    cid_app = sim["confirmation"]["id"]
    val, relu = valider_conf(adm_cookie, cid_app, tok_ass, deleg_it)
    app_id = int(val["reference"])
    show("POST /v1/applications valide + reference relue", relu["resultat"] == "cree" and app_id > 0, relu)

    # Rejeu d'une confirmation deja validee -> 409
    sv_rejeu, _ = call("POST", f"/confirmations/{cid_app}/valider", {"empreinte": val["empreinte"]}, cookie=adm_cookie)
    show("Rejeu d'une confirmation deja validee -> 409", sv_rejeu == 409, sv_rejeu)

    # PUT avec seulement nom : description, entite_code et actif sont conserves et affiches avant/apres sur la carte
    s, sim_part = call("PUT", f"/v1/applications/{app_id}?dry_run=true",
                       {"nom": "ZZ1A App 1 Renommee"}, bearer=tok_ass, delegation=deleg_it)
    show("PUT /v1/applications partiel conserve description/actif/entite",
         s == 200 and sim_part["description"] == desc_longue and sim_part["actif"] is False
         and sim_part["entite_code"] == "ZZ1A_ENT", sim_part)
    _, carte_app = call("GET", f"/confirmations/{sim_part['confirmation']['id']}", cookie=adm_cookie)
    champs_app = {r["champ"]: r["valeur"] for r in carte_app["recapitulatif"]}
    show("Carte application_modification montre avant/apres (description, actif)",
         champs_app.get("description_precedente") == desc_longue and champs_app.get("actif_precedent") == "non"
         and champs_app.get("actif") == "non", champs_app)
    valider_conf(adm_cookie, sim_part["confirmation"]["id"], tok_ass, deleg_it)

    s, app_lue = call("GET", f"/v1/applications/{app_id}", bearer=tok_outil)
    show("Application modifiee relue (actif reste False, description intacte)",
         s == 200 and app_lue["nom"] == "ZZ1A App 1 Renommee" and app_lue["actif"] is False
         and app_lue["description"] == desc_longue, app_lue)

    s, sim_d = call("DELETE", f"/v1/applications/{app_id}?dry_run=true", bearer=tok_ass, delegation=deleg_it)
    show("DELETE /v1/applications dry_run", s == 200 and sim_d["resultat"] == "supprime", sim_d)
    _, relu_d = valider_conf(adm_cookie, sim_d["confirmation"]["id"], tok_ass, deleg_it)
    show("DELETE /v1/applications valide (supprime)", relu_d["effet"] == "supprime" and relu_d["resultat"] is None, relu_d)
    s, _ = call("GET", f"/v1/applications/{app_id}", bearer=tok_outil)
    show("Application supprimee -> 404", s == 404, s)

    # 5. Natures de tickets + parametres tickets via 0c
    s, sim_nc = call("POST", "/v1/tickets/natures?dry_run=true",
                     {"code": "zz1a_nat", "libelle": "ZZ1A Nature", "signale_securite": False, "actif": True, "ordre": 50},
                     bearer=tok_ass, delegation=deleg_it)
    show("POST /v1/tickets/natures dry_run", s == 200 and "confirmation" in sim_nc, sim_nc)
    val_n, _ = valider_conf(adm_cookie, sim_nc["confirmation"]["id"], tok_ass, deleg_it)
    nat_id = int(val_n["reference"])

    s, sim_nu = call("PUT", f"/v1/tickets/natures/{nat_id}?dry_run=true", {"libelle": "ZZ1A Nature Maj", "actif": False},
                     bearer=tok_ass, delegation=deleg_it)
    show("PUT /v1/tickets/natures dry_run", s == 200 and sim_nu["libelle"] == "ZZ1A Nature Maj", sim_nu)
    valider_conf(adm_cookie, sim_nu["confirmation"]["id"], tok_ass, deleg_it)

    nouveaux_params = {"cloture_auto_jours": 14, "delais_cibles_heures": params_init["delais_cibles_heures"],
                       "pj_taille_max_mio": params_init["pj_taille_max_mio"],
                       "pj_plafond_global_mio": params_init["pj_plafond_global_mio"]}
    s, sim_pt = call("PUT", "/v1/parametres/tickets?dry_run=true", nouveaux_params, bearer=tok_ass, delegation=deleg_it)
    show("PUT /v1/parametres/tickets dry_run", s == 200 and sim_pt["cloture_auto_jours"] == 14, sim_pt)
    valider_conf(adm_cookie, sim_pt["confirmation"]["id"], tok_ass, deleg_it)
    s, pt_lu = call("GET", "/v1/parametres/tickets", bearer=tok_ro)
    show("Parametres tickets mis a jour", s == 200 and pt_lu["cloture_auto_jours"] == 14, pt_lu)
    # Restauration des parametres tickets initiaux
    call("PUT", "/parametres/tickets", params_init, cookie=adm_cookie)

    # 5bis. A25 : nombre max de pieces jointes par ticket (ecran, /v1, carte assistant, concurrence)
    show("A25 GET /parametres/tickets expose pj_max_par_ticket (defaut 5)",
         params_init.get("pj_max_par_ticket") == 5, params_init.get("pj_max_par_ticket"))
    s, lu_t = call("GET", "/v1/parametres/tickets", bearer=tok_ro)
    show("A25 GET /v1/parametres/tickets expose pj_max_par_ticket (defaut 5)",
         s == 200 and lu_t.get("pj_max_par_ticket") == 5, (s, lu_t.get("pj_max_par_ticket")))
    invalides = (0, 21, "", "\u00b2", True, False)
    for valeur in invalides:
        s, _ = call("PUT", "/parametres/tickets", {"pj_max_par_ticket": valeur}, cookie=adm_cookie)
        show(f"A25 PUT ecran valeur invalide {valeur!r} -> 422", s == 422, s)
    s, _ = call("PUT", "/parametres/tickets", {"pj_max_par_ticket": 8, "inconnu": 1}, cookie=adm_cookie)
    show("A25 PUT ecran champ en trop -> 422", s == 422, s)
    for valeur in invalides:
        s, _ = call("PUT", "/v1/parametres/tickets?dry_run=true", {"pj_max_par_ticket": valeur},
                    bearer=tok_ass, delegation=deleg_it)
        show(f"A25 PUT /v1 valeur invalide {valeur!r} -> 422", s == 422, s)
    s, _ = call("PUT", "/v1/parametres/tickets?dry_run=true",
                {"pj_max_par_ticket": 8, "inconnu": 1}, bearer=tok_ass, delegation=deleg_it)
    show("A25 PUT /v1 champ en trop -> 422", s == 422, s)
    s, _ = call("PUT", "/parametres/tickets", {"pj_max_par_ticket": 8}, cookie=rh_cookie)
    show("A25 PUT ecran RH -> 403", s == 403, s)
    s, _ = call("PUT", "/v1/parametres/tickets?dry_run=true", {"pj_max_par_ticket": 8}, bearer=tok_ro)
    show("A25 PUT /v1 jeton lecture -> 403", s == 403, s)
    s, relu = call("GET", "/v1/parametres/tickets", bearer=tok_ro)
    show("A25 valeurs inchangees apres refus",
         s == 200 and relu.get("pj_max_par_ticket") == 5, relu.get("pj_max_par_ticket"))

    s, cur = call("GET", "/parametres/tickets", cookie=adm_cookie)
    cible_cloture = 8 if cur["cloture_auto_jours"] != 8 else 9
    call("PUT", "/parametres/tickets", {"cloture_auto_jours": cible_cloture}, cookie=adm_cookie)
    s, lu_sans = call("GET", "/v1/parametres/tickets", bearer=tok_ro)
    show("A25 PUT ecran champ absent laisse pj_max_par_ticket inchange",
         s == 200 and lu_sans.get("pj_max_par_ticket") == 5, lu_sans.get("pj_max_par_ticket"))
    s, sim_t = call("PUT", "/v1/parametres/tickets?dry_run=true", {"cloture_auto_jours": cible_cloture},
                    bearer=tok_ass, delegation=deleg_it)
    show("A25 PUT /v1 champ absent : simulation assistant",
         s == 200 and sim_t.get("pj_max_par_ticket") == 5 and "confirmation" in sim_t, sim_t)
    s, carte_t = call("GET", f"/confirmations/{sim_t['confirmation']['id']}", cookie=adm_cookie)
    champs_t = {ligne["champ"]: ligne["valeur"] for ligne in carte_t.get("recapitulatif", [])}
    show("A25 carte assistant : pj_max_par_ticket present",
         s == 200 and champs_t.get("pj_max_par_ticket") == "5", champs_t.get("pj_max_par_ticket"))
    valider_conf(adm_cookie, sim_t["confirmation"]["id"], tok_ass, deleg_it)
    s, lu_apres = call("GET", "/v1/parametres/tickets", bearer=tok_ro)
    show("A25 PUT /v1 champ absent laisse pj_max_par_ticket inchange apres validation",
         s == 200 and lu_apres.get("pj_max_par_ticket") == 5, lu_apres.get("pj_max_par_ticket"))

    s, sim_nb = call("PUT", "/v1/parametres/tickets?dry_run=true", {"pj_max_par_ticket": 6},
                     bearer=tok_ass, delegation=deleg_it)
    show("A25 PUT /v1 pj_max_par_ticket dry_run assistant",
         s == 200 and sim_nb.get("pj_max_par_ticket") == 6 and "confirmation" in sim_nb, sim_nb)
    valider_conf(adm_cookie, sim_nb["confirmation"]["id"], tok_ass, deleg_it)
    with Session(engine) as sdb:
        tr_t = sdb.exec(select(AuditLog).where(AuditLog.action == "api_parametres_tickets")
                        .order_by(AuditLog.id.desc())).all()
    show("A25 trace /v1 ancienne->nouvelle valeur",
         bool(tr_t) and "pj_max_par_ticket=5->6" in (tr_t[0].detail or ""),
         tr_t[0].detail if tr_t else None)
    call("PUT", "/parametres/tickets", {"pj_max_par_ticket": 5}, cookie=adm_cookie)
    with Session(engine) as sdb:
        dernier = sdb.exec(select(AuditLog).order_by(AuditLog.id.desc())).first()
        id_min = dernier.id if dernier else 0
    res_pre = _en_parallele([
        lambda: call("PUT", "/parametres/tickets", {"pj_max_par_ticket": 8}, cookie=adm_cookie),
        lambda: call("PUT", "/parametres/tickets", {"pj_max_par_ticket": 12}, cookie=adm_cookie),
    ])
    show("A25 deux enregistrements simultanes reussissent",
         [r[0] for r in res_pre] == [200, 200], [r[0] for r in res_pre])
    with Session(engine) as sdb:
        traces = sdb.exec(select(AuditLog).where(AuditLog.action == "tickets_parametres_maj",
                                                 AuditLog.id > id_min).order_by(AuditLog.id)).all()
    valeurs = []
    for trace in traces:
        for morceau in (trace.detail or "").split(" ; "):
            if morceau.startswith("pj_max_par_ticket=") and "->" in morceau:
                av, ap = morceau.split("=", 1)[1].split("->", 1)
                valeurs.append((int(av), int(ap)))
    show("A25 traces simultanees chainees 5->8->12 ou 5->12->8, jamais deux 5->",
         valeurs in ([(5, 8), (8, 12)], [(5, 12), (12, 8)]), valeurs)
    with Session(engine) as sdb:
        row = sdb.get(Setting, "pj_max_par_ticket")
        if row is None:
            sdb.add(Setting(key="pj_max_par_ticket", value="abc"))
        else:
            row.value = "abc"
        sdb.commit()
    s, cfg_ill = call("GET", "/parametres/tickets", cookie=adm_cookie)
    show("A25 valeur illisible en base -> 5, jamais 500",
         s == 200 and cfg_ill.get("pj_max_par_ticket") == 5, (s, cfg_ill.get("pj_max_par_ticket")))
    call("PUT", "/parametres/tickets", params_init, cookie=adm_cookie)

    # 5ter. Durees de previsions, statistiques et renouvellements (/v1 et ecran, lot 6)
    s_pre, pre_init = call("GET", "/parametres/previsions", cookie=adm_cookie)
    s_ren, ren_init = call("GET", "/parametres/renouvellements", cookie=adm_cookie)
    assert s_pre == 200 and s_ren == 200, f"lecture reglages durees: {s_pre} {s_ren}"
    cible_pre_max = 90 if pre_init["previsions_max_mois"] != 90 else 120
    cible_pre_fen = 24 if cible_pre_max >= 24 and pre_init["fenetre_defaut_mois"] != 24 else 12
    cible_ech = 90 if ren_init["echeance_max_mois"] != 90 else 120
    cible_hdef = 6 if ren_init["horizon_defaut_mois"] != 6 else 9
    cible_hmax = 36 if ren_init["horizon_max_mois"] != 36 else 48
    s, lu_pre = call("GET", "/v1/parametres/previsions", bearer=tok_ro)
    show("GET /v1/parametres/previsions (parametrage_lecture global)",
         s == 200 and lu_pre["previsions_max_mois"] == pre_init["previsions_max_mois"]
         and lu_pre["fenetre_defaut_mois"] == pre_init["fenetre_defaut_mois"], lu_pre)
    s, lu_ren = call("GET", "/v1/parametres/renouvellements", bearer=tok_ro)
    show("GET /v1/parametres/renouvellements (parametrage_lecture global)",
         s == 200 and lu_ren["echeance_max_mois"] == ren_init["echeance_max_mois"]
         and lu_ren["horizon_defaut_mois"] == ren_init["horizon_defaut_mois"]
         and lu_ren["horizon_max_mois"] == ren_init["horizon_max_mois"], lu_ren)
    for chemin in ("/v1/parametres/previsions", "/v1/parametres/renouvellements"):
        s, _ = call("GET", chemin, bearer=tok_lim, delegation=deleg_lim)
        show(f"GET {chemin} portee limitee -> 403", s == 403, s)
        s, _ = call("GET", chemin, bearer=tok_ass, delegation=deleg_rh)
        show(f"GET {chemin} assistant RH -> 403", s == 403, s)
    s, _ = call("PUT", "/v1/parametres/previsions?dry_run=true",
                {"previsions_max_mois": cible_pre_max, "fenetre_defaut_mois": cible_pre_fen}, bearer=tok_ro)
    show("PUT /v1/parametres/previsions sans parametrage_ecriture -> 403", s == 403, s)
    for chemin, corps in (
        ("/v1/parametres/previsions", {"previsions_max_mois": 11, "fenetre_defaut_mois": 12}),
        ("/v1/parametres/previsions", {"previsions_max_mois": "x", "fenetre_defaut_mois": 12}),
        ("/v1/parametres/previsions", {"previsions_max_mois": True, "fenetre_defaut_mois": 12}),
        ("/v1/parametres/previsions", {"previsions_max_mois": 12, "fenetre_defaut_mois": 60}),
        ("/v1/parametres/renouvellements", {"echeance_max_mois": 121, "horizon_defaut_mois": 3,
                                            "horizon_max_mois": 24}),
        ("/v1/parametres/renouvellements", {"echeance_max_mois": 60, "horizon_defaut_mois": 3,
                                            "horizon_max_mois": 61}),
    ):
        s, _ = call("PUT", chemin + "?dry_run=true", corps, bearer=tok_ass, delegation=deleg_it)
        show(f"PUT {chemin} valeur invalide -> 422", s == 422, (chemin, corps, s))
    s, _ = call("PUT", "/v1/parametres/previsions",
                {"previsions_max_mois": cible_pre_max, "fenetre_defaut_mois": cible_pre_fen},
                bearer=tok_ass, delegation=deleg_it)
    show("PUT /v1/parametres/previsions assistant sans simulation -> 403", s == 403, s)
    s, _ = call("PUT", "/v1/parametres/renouvellements?dry_run=true",
                {"echeance_max_mois": cible_ech, "horizon_defaut_mois": cible_hdef,
                 "horizon_max_mois": cible_hmax}, bearer=tok_lim, delegation=deleg_lim)
    show("PUT /v1/parametres/renouvellements portee limitee -> 403", s == 403, s)
    s, lu_pre2 = call("GET", "/v1/parametres/previsions", bearer=tok_ro)
    show("valeurs previsions inchangees apres refus", s == 200
         and lu_pre2["previsions_max_mois"] == pre_init["previsions_max_mois"]
         and lu_pre2["fenetre_defaut_mois"] == pre_init["fenetre_defaut_mois"], lu_pre2)

    with Session(engine) as sdb:
        base_traces_pre = len(sdb.exec(select(AuditLog).where(AuditLog.action == "api_parametres_previsions")).all())
        base_traces_ren = len(sdb.exec(select(AuditLog).where(AuditLog.action == "api_parametres_renouvellements")).all())
    corps_pre = {"previsions_max_mois": cible_pre_max, "fenetre_defaut_mois": cible_pre_fen}
    s, sim_pre = call("PUT", "/v1/parametres/previsions?dry_run=true", corps_pre,
                      bearer=tok_ass, delegation=deleg_it)
    show("PUT /v1/parametres/previsions dry_run assistant",
         s == 200 and sim_pre["simulation"] is True and sim_pre["previsions_max_mois"] == cible_pre_max
         and "confirmation" in sim_pre, sim_pre)
    s, carte_pre = call("GET", f"/confirmations/{sim_pre['confirmation']['id']}", cookie=adm_cookie)
    champs_pre = {ligne["champ"]: ligne["valeur"] for ligne in carte_pre.get("recapitulatif", [])}
    show("carte previsions : valeurs proposees",
         s == 200 and champs_pre.get("previsions_max_mois") == str(cible_pre_max)
         and champs_pre.get("fenetre_defaut_mois") == str(cible_pre_fen), champs_pre)
    valider_conf(adm_cookie, sim_pre["confirmation"]["id"], tok_ass, deleg_it)
    s, lu_pre3 = call("GET", "/v1/parametres/previsions", bearer=tok_ro)
    show("previsions /v1 apres validation", s == 200 and lu_pre3["previsions_max_mois"] == cible_pre_max
         and lu_pre3["fenetre_defaut_mois"] == cible_pre_fen, lu_pre3)
    with Session(engine) as sdb:
        tr_pre = sdb.exec(select(AuditLog).where(AuditLog.action == "api_parametres_previsions")
                          .order_by(AuditLog.id.desc())).all()
    show("une seule trace api_parametres_previsions",
         len(tr_pre) == base_traces_pre + 1 and tr_pre[0].actor == "api:ZZ1A_Ass"
         and tr_pre[0].confirme_par == ADMIN and tr_pre[0].target == "parametres/previsions"
         and f"previsions_max_mois={pre_init['previsions_max_mois']}->{cible_pre_max}" in (tr_pre[0].detail or ""),
         [(a.action, a.actor, a.target, a.detail) for a in tr_pre[:1]])
    call("PUT", "/parametres/previsions",
         {"previsions_max_mois": pre_init["previsions_max_mois"],
          "fenetre_defaut_mois": pre_init["fenetre_defaut_mois"]}, cookie=adm_cookie)

    corps_ren = {"echeance_max_mois": cible_ech, "horizon_defaut_mois": cible_hdef,
                 "horizon_max_mois": cible_hmax}
    s, sim_ren = call("PUT", "/v1/parametres/renouvellements?dry_run=true", corps_ren,
                      bearer=tok_ass, delegation=deleg_it)
    show("PUT /v1/parametres/renouvellements dry_run assistant",
         s == 200 and sim_ren["simulation"] is True and sim_ren["horizon_max_mois"] == cible_hmax
         and "confirmation" in sim_ren, sim_ren)
    valider_conf(adm_cookie, sim_ren["confirmation"]["id"], tok_ass, deleg_it)
    s, lu_ren3 = call("GET", "/v1/parametres/renouvellements", bearer=tok_ro)
    show("renouvellements /v1 apres validation",
         s == 200 and lu_ren3["echeance_max_mois"] == cible_ech
         and lu_ren3["horizon_defaut_mois"] == cible_hdef and lu_ren3["horizon_max_mois"] == cible_hmax, lu_ren3)
    s, ecran_ren = call("GET", "/renouvellements", cookie=adm_cookie)
    show("ecran renouvellements suit l'horizon par defaut regle",
         s == 200 and ecran_ren["horizon_mois"] == cible_hdef
         and ecran_ren["horizon_defaut_mois"] == cible_hdef and ecran_ren["horizon_max_mois"] == cible_hmax, ecran_ren)
    s, ecran_ren0 = call("GET", "/renouvellements?horizon_mois=0", cookie=adm_cookie)
    show("parametre explicite horizon_mois=0 garde la priorite", s == 200 and ecran_ren0["horizon_mois"] == 0,
         ecran_ren0.get("horizon_mois") if isinstance(ecran_ren0, dict) else ecran_ren0)
    with Session(engine) as sdb:
        tr_ren = sdb.exec(select(AuditLog).where(AuditLog.action == "api_parametres_renouvellements")
                          .order_by(AuditLog.id.desc())).all()
    show("une seule trace api_parametres_renouvellements",
         len(tr_ren) == base_traces_ren + 1 and tr_ren[0].actor == "api:ZZ1A_Ass"
         and tr_ren[0].confirme_par == ADMIN and tr_ren[0].target == "parametres/renouvellements",
         [(a.action, a.actor, a.target) for a in tr_ren[:1]])
    call("PUT", "/parametres/renouvellements",
         {"echeance_max_mois": ren_init["echeance_max_mois"],
          "horizon_defaut_mois": ren_init["horizon_defaut_mois"],
          "horizon_max_mois": ren_init["horizon_max_mois"]}, cookie=adm_cookie)

    # 5quater. Concurrence des durees : verrouillage des lignes et cle absente -> 409.
    call("PUT", "/parametres/previsions",
         {"previsions_max_mois": 60, "fenetre_defaut_mois": 12}, cookie=adm_cookie)
    id_pre = _dernier_audit_id()
    res_pre = _en_parallele([
        lambda: call("PUT", "/parametres/previsions",
                     {"previsions_max_mois": 80, "fenetre_defaut_mois": 12}, cookie=adm_cookie),
        lambda: call("PUT", "/parametres/previsions",
                     {"previsions_max_mois": 100, "fenetre_defaut_mois": 12}, cookie=adm_cookie),
    ])
    show("previsions : deux ecritures simultanees reussissent", [r[0] for r in res_pre] == [200, 200],
         [r[0] for r in res_pre])
    chaine_pre = _transitions_durees("previsions_parametres_maj", "previsions_max_mois", id_pre)
    show("previsions : traces chainees 60->80->100 ou 60->100->80, jamais deux 60->",
         chaine_pre in ([(60, 80), (80, 100)], [(60, 100), (100, 80)]), chaine_pre)
    s, fin_pre = call("GET", "/v1/parametres/previsions", bearer=tok_ro)
    show("previsions : valeur finale egale au dernier changement",
         s == 200 and bool(chaine_pre) and fin_pre["previsions_max_mois"] == chaine_pre[-1][1], fin_pre)

    call("PUT", "/parametres/renouvellements",
         {"echeance_max_mois": 60, "horizon_defaut_mois": 3, "horizon_max_mois": 24}, cookie=adm_cookie)
    id_ren = _dernier_audit_id()
    res_ren = _en_parallele([
        lambda: call("PUT", "/parametres/renouvellements",
                     {"echeance_max_mois": 80, "horizon_defaut_mois": 3, "horizon_max_mois": 24}, cookie=adm_cookie),
        lambda: call("PUT", "/parametres/renouvellements",
                     {"echeance_max_mois": 100, "horizon_defaut_mois": 3, "horizon_max_mois": 24}, cookie=adm_cookie),
    ])
    show("renouvellements : deux ecritures simultanees reussissent", [r[0] for r in res_ren] == [200, 200],
         [r[0] for r in res_ren])
    chaine_ren = _transitions_durees("renouvellements_parametres_maj", "echeance_max_mois", id_ren)
    show("renouvellements : traces chainees 60->80->100 ou 60->100->80, jamais deux 60->",
         chaine_ren in ([(60, 80), (80, 100)], [(60, 100), (100, 80)]), chaine_ren)
    s, fin_ren = call("GET", "/v1/parametres/renouvellements", bearer=tok_ro)
    show("renouvellements : valeur finale egale au dernier changement",
         s == 200 and bool(chaine_ren) and fin_ren["echeance_max_mois"] == chaine_ren[-1][1], fin_ren)

    with Session(engine) as sdb:
        for row in sdb.exec(select(Setting).where(Setting.key.in_(
                ("previsions_max_mois", "previsions_fenetre_defaut_mois",
                 "renouvellement_echeance_max_mois", "renouvellement_horizon_defaut_mois",
                 "renouvellement_horizon_max_mois")))).all():
            sdb.delete(row)
        sdb.commit()
    r_abs_pre, bloque_pre, fini_pre = _cle_absente_409(
        "/parametres/previsions", {"previsions_max_mois": 100, "fenetre_defaut_mois": 12},
        "previsions_max_mois", "80", adm_cookie)
    show("previsions : cle absente tenue ouverte -> 409, pas de 500",
         bloque_pre and fini_pre and r_abs_pre is not None and r_abs_pre[0] == 409,
         (bloque_pre, fini_pre, r_abs_pre[0] if r_abs_pre else None))
    r_abs_ren, bloque_ren, fini_ren = _cle_absente_409(
        "/parametres/renouvellements",
        {"echeance_max_mois": 100, "horizon_defaut_mois": 3, "horizon_max_mois": 24},
        "renouvellement_echeance_max_mois", "80", adm_cookie)
    show("renouvellements : cle absente tenue ouverte -> 409, pas de 500",
         bloque_ren and fini_ren and r_abs_ren is not None and r_abs_ren[0] == 409,
         (bloque_ren, fini_ren, r_abs_ren[0] if r_abs_ren else None))

    mauvais = []
    for tour in range(10):
        with Session(engine) as sdb:
            for row in sdb.exec(select(Setting).where(Setting.key.in_(
                    ("previsions_max_mois", "previsions_fenetre_defaut_mois")))).all():
                sdb.delete(row)
            sdb.commit()
        res_abs = _en_parallele([
            lambda: call("PUT", "/parametres/previsions",
                         {"previsions_max_mois": 12, "fenetre_defaut_mois": 12}, cookie=adm_cookie),
            lambda: call("PUT", "/parametres/previsions",
                         {"previsions_max_mois": 60, "fenetre_defaut_mois": 24}, cookie=adm_cookie),
        ])
        with Session(engine) as sdb:
            lues = {r.key: int(r.value) for r in sdb.exec(select(Setting).where(Setting.key.in_(
                ("previsions_max_mois", "previsions_fenetre_defaut_mois")))).all()}
        statuts = [r[0] for r in res_abs]
        maximum_lu = lues.get("previsions_max_mois", 60)
        fenetre_lue = lues.get("previsions_fenetre_defaut_mois", 12)
        if statuts != [200, 200] or fenetre_lue > maximum_lu:
            mauvais.append((tour, statuts, lues))
    show("previsions : cles absentes, max 12 vs defaut 24 en parallele x10 : jamais defaut > maximum, jamais 500",
         not mauvais, mauvais)
    call("PUT", "/parametres/previsions",
         {"previsions_max_mois": pre_init["previsions_max_mois"],
          "fenetre_defaut_mois": pre_init["fenetre_defaut_mois"]}, cookie=adm_cookie)
    call("PUT", "/parametres/renouvellements",
         {"echeance_max_mois": ren_init["echeance_max_mois"],
          "horizon_defaut_mois": ren_init["horizon_defaut_mois"],
          "horizon_max_mois": ren_init["horizon_max_mois"]}, cookie=adm_cookie)

    # 5bis. Parametre duree des sortis recents de la page d'accueil (GET/PUT /v1/parametres/accueil)
    s_acc0, acc_init = call("GET", "/parametres/accueil", cookie=adm_cookie)
    assert s_acc0 == 200 and "jours_sortis_recents" in acc_init, f"lecture accueil initiale: {s_acc0} {acc_init}"
    valeur_init = acc_init["jours_sortis_recents"]
    cible_acc = 45 if valeur_init != 45 else 30
    s, acc_lu = call("GET", "/v1/parametres/accueil", bearer=tok_ro)
    show("GET /v1/parametres/accueil (parametrage_lecture global)",
         s == 200 and acc_lu["jours_sortis_recents"] == valeur_init, acc_lu)
    s, _ = call("GET", "/v1/parametres/accueil", bearer=tok_lim, delegation=deleg_lim)
    show("GET /v1/parametres/accueil (portee limitee) -> 403", s == 403, s)
    s, _ = call("GET", "/v1/parametres/accueil", bearer=tok_ass, delegation=deleg_rh)
    show("GET /v1/parametres/accueil (assistant RH) -> 403", s == 403, s)
    s, _ = call("PUT", "/v1/parametres/accueil?dry_run=true", {"jours_sortis_recents": cible_acc},
                bearer=tok_ro)
    show("PUT /v1/parametres/accueil sans parametrage_ecriture -> 403", s == 403, s)
    for invalide in (6, 366, "\u00b2", ""):
        s, _ = call("PUT", "/v1/parametres/accueil?dry_run=true", {"jours_sortis_recents": invalide},
                    bearer=tok_ass, delegation=deleg_it)
        show(f"PUT /v1/parametres/accueil valeur invalide {invalide!r} -> 422", s == 422, s)
    s, _ = call("PUT", "/v1/parametres/accueil", {"jours_sortis_recents": cible_acc}, bearer=tok_ass, delegation=deleg_it)
    show("PUT /v1/parametres/accueil assistant sans simulation -> 403", s == 403, s)
    s, _ = call("PUT", "/v1/parametres/accueil?dry_run=true", {"jours_sortis_recents": cible_acc},
                bearer=tok_lim, delegation=deleg_lim)
    show("PUT /v1/parametres/accueil portee limitee -> 403", s == 403, s)
    s, acc_apres = call("GET", "/v1/parametres/accueil", bearer=tok_ro)
    show("valeur inchangee apres refus et valeurs invalides",
         s == 200 and acc_apres["jours_sortis_recents"] == valeur_init, acc_apres)
    with Session(engine) as sdb:
        avant_trace = len(sdb.exec(select(AuditLog).where(AuditLog.action == "api_parametres_accueil")).all())
    s, sim_acc = call("PUT", "/v1/parametres/accueil?dry_run=true", {"jours_sortis_recents": cible_acc},
                      bearer=tok_ass, delegation=deleg_it)
    show("PUT /v1/parametres/accueil dry_run (assistant)",
         s == 200 and sim_acc["simulation"] is True and sim_acc["jours_sortis_recents"] == cible_acc
         and "confirmation" in sim_acc, sim_acc)
    s, acc_dry = call("GET", "/v1/parametres/accueil", bearer=tok_ro)
    show("simulation accueil n'ecrit rien", s == 200 and acc_dry["jours_sortis_recents"] == valeur_init, acc_dry)
    s, carte_acc = call("GET", f"/confirmations/{sim_acc['confirmation']['id']}", cookie=adm_cookie)
    champs_acc = {ligne["champ"]: ligne["valeur"] for ligne in carte_acc.get("recapitulatif", [])}
    show("carte de confirmation accueil : Sortis recents (jours) = cible",
         s == 200 and champs_acc.get("jours_sortis_recents") == str(cible_acc), champs_acc)
    with Session(engine) as sdb:
        trace_dry = len(sdb.exec(select(AuditLog).where(AuditLog.action == "api_parametres_accueil")).all())
    show("aucune trace api_parametres_accueil avant validation", trace_dry == avant_trace,
         f"{avant_trace}->{trace_dry}")
    valider_conf(adm_cookie, sim_acc["confirmation"]["id"], tok_ass, deleg_it)
    s, acc_val = call("GET", "/v1/parametres/accueil", bearer=tok_ro)
    show("GET /v1/parametres/accueil apres validation = cible",
         s == 200 and acc_val["jours_sortis_recents"] == cible_acc, acc_val)
    with Session(engine) as sdb:
        traces_acc = sdb.exec(select(AuditLog).where(AuditLog.action == "api_parametres_accueil")
                              .order_by(AuditLog.id.desc())).all()
    show("une seule trace api_parametres_accueil, cible et detail",
         len(traces_acc) == avant_trace + 1 and traces_acc[0].actor == "api:ZZ1A_Ass"
         and traces_acc[0].confirme_par == ADMIN and traces_acc[0].target == "parametres/accueil"
         and f"jours_sortis_recents : {valeur_init} -> {cible_acc}" in (traces_acc[0].detail or ""),
         [(a.action, a.actor, a.target, a.detail) for a in traces_acc[:1]])

    def _max_audit():
        with Session(engine) as sdb:
            dernier = sdb.exec(select(AuditLog).order_by(AuditLog.id.desc())).first()
            return dernier.id if dernier else 0

    def _traces_acc(depuis, action):
        with Session(engine) as sdb:
            return sdb.exec(select(AuditLog).where(
                AuditLog.id > depuis, AuditLog.action == action, AuditLog.target == "parametres/accueil",
            ).order_by(AuditLog.id)).all()

    attendus = (["jours_sortis_recents : 90 -> 30", "jours_sortis_recents : 30 -> 45"],
                ["jours_sortis_recents : 90 -> 45", "jours_sortis_recents : 45 -> 30"])
    mauvais_ecran, mauvais_v1 = [], []
    for tour in range(5):
        call("PUT", "/parametres/accueil", {"jours_sortis_recents": 90}, cookie=adm_cookie)
        depuis = _max_audit()
        res_conc = _en_parallele([
            lambda: call("PUT", "/parametres/accueil", {"jours_sortis_recents": 30}, cookie=adm_cookie),
            lambda: call("PUT", "/parametres/accueil", {"jours_sortis_recents": 45}, cookie=adm_cookie),
        ])
        details = [a.detail for a in _traces_acc(depuis, "parametrage")]
        if [r[0] for r in res_conc] != [200, 200] or details not in attendus:
            mauvais_ecran.append((tour, [r[0] for r in res_conc], details))
    show("concurrence ecran accueil : 5 tours 90 -> 30/45, traces sequentielles, ancienne valeur juste",
         not mauvais_ecran, mauvais_ecran)

    for tour in range(5):
        call("PUT", "/parametres/accueil", {"jours_sortis_recents": 90}, cookie=adm_cookie)
        s_sim, sim = call("PUT", "/v1/parametres/accueil?dry_run=true", {"jours_sortis_recents": 45},
                          bearer=tok_ass, delegation=deleg_it)
        assert s_sim == 200 and "confirmation" in sim, (s_sim, sim)
        cid = sim["confirmation"]["id"]
        s_carte, carte = call("GET", f"/confirmations/{cid}", cookie=adm_cookie)
        assert s_carte == 200 and carte["statut"] == "en_attente", (s_carte, carte)
        depuis = _max_audit()
        res_conc = _en_parallele([
            lambda: call("PUT", "/parametres/accueil", {"jours_sortis_recents": 30}, cookie=adm_cookie),
            lambda: call("POST", f"/confirmations/{cid}/valider", {"empreinte": carte["empreinte"]},
                         cookie=adm_cookie),
        ])
        with Session(engine) as sdb:
            traces = sdb.exec(select(AuditLog).where(
                AuditLog.id > depuis, AuditLog.target == "parametres/accueil",
                AuditLog.action.in_(("parametrage", "api_parametres_accueil")),
            ).order_by(AuditLog.id)).all()
        details = [(a.action, (a.detail or "").split(" ; ")[0]) for a in traces]
        attendus_mix = (
            [("parametrage", "jours_sortis_recents : 90 -> 30"),
             ("api_parametres_accueil", "jours_sortis_recents : 30 -> 45")],
            [("api_parametres_accueil", "jours_sortis_recents : 90 -> 45"),
             ("parametrage", "jours_sortis_recents : 45 -> 30")],
        )
        ok_mix = ([r[0] for r in res_conc] == [200, 200] and details in attendus_mix) or (
            [r[0] for r in res_conc] == [200, 409]
            and details == [("parametrage", "jours_sortis_recents : 90 -> 30")]
        )
        if not ok_mix:
            mauvais_v1.append((tour, [r[0] for r in res_conc], details))
    show("concurrence ecran + /v1 accueil : 5 tours 90 -> 30/45, traces sequentielles, ancienne valeur juste",
         not mauvais_v1, mauvais_v1)

    mauvais_abs = []
    for tour in range(5):
        with Session(engine) as sdb:
            for row in sdb.exec(select(Setting).where(
                    Setting.key == "accueil_jours_sortis_recents")).all():
                sdb.delete(row)
            sdb.commit()
        depuis = _max_audit()
        res_abs = _en_parallele([
            lambda: call("PUT", "/parametres/accueil", {"jours_sortis_recents": 30}, cookie=adm_cookie),
            lambda: call("PUT", "/parametres/accueil", {"jours_sortis_recents": 45}, cookie=adm_cookie),
        ])
        details = [a.detail for a in _traces_acc(depuis, "parametrage")]
        s_fin, fin = call("GET", "/parametres/accueil", cookie=adm_cookie)
        ok_abs = ([r[0] for r in res_abs] == [200, 200] and details in attendus
                  and s_fin == 200
                  and fin["jours_sortis_recents"] == int(details[-1].rsplit("->", 1)[1].strip()))
        if not ok_abs:
            mauvais_abs.append((tour, [r[0] for r in res_abs], details, s_fin, fin))
    show("sortis recents : ligne absente, ecran + ecran x5, traces depuis le defaut 90, "
         "valeur finale = derniere trace, jamais 500", not mauvais_abs, mauvais_abs)
    call("PUT", "/parametres/accueil", {"jours_sortis_recents": valeur_init}, cookie=adm_cookie)

    # La carte de la personne porte les durees de la veille proposees par l'assistant (conservation allongee).
    durees = {"correctif_veille_intervalle_heures": 12, "correctif_veille_alerte_heures": 72,
              "correctif_veille_conservation_jours": 365}
    s, sim_d = call("PUT", "/v1/parametres/tickets?dry_run=true", durees, bearer=tok_ass, delegation=deleg_it)
    show("durees de la veille : proposition de l'assistant", s == 200 and "confirmation" in sim_d, sim_d)
    s, carte_d = call("GET", f"/confirmations/{sim_d['confirmation']['id']}", cookie=adm_cookie)
    lignes = {ligne["champ"]: ligne["valeur"] for ligne in carte_d.get("recapitulatif", [])}
    show("durees de la veille : les trois valeurs sur la carte de confirmation",
         s == 200 and {cle: lignes.get(cle) for cle in durees} == {cle: str(v) for cle, v in durees.items()}, lignes)

    # 6. Listes souples (types, services, categories-besoin) + gammes + TOCTOU cascade / couts / 409 utilise
    for kind in ("types", "services", "categories-besoin"):
        s, sc = call("POST", f"/v1/parametres/{kind}?dry_run=true", {"nom": f"ZZ1A_{kind}_1", "actif": True},
                     bearer=tok_ass, delegation=deleg_it)
        show(f"POST /v1/parametres/{kind} dry_run", s == 200 and "confirmation" in sc, sc)
        vc, _ = valider_conf(adm_cookie, sc["confirmation"]["id"], tok_ass, deleg_it)
        item_id = int(vc["reference"])

        # Test TOCTOU sur 'services' : modifier entre simulation et clic -> 409 situation_modifiee
        if kind == "services":
            s_t, sim_toctou = call("PUT", f"/v1/parametres/services/{item_id}?dry_run=true",
                                   {"nom": "ZZ1A_services_toctou", "actif": True}, bearer=tok_ass, delegation=deleg_it)
            assert s_t == 200
            cid = sim_toctou["confirmation"]["id"]
            _, carte_t = call("GET", f"/confirmations/{cid}", cookie=adm_cookie)
            call("PUT", f"/parametres/services/{item_id}", {"nom": "ZZ1A_services_conc", "actif": True}, cookie=adm_cookie)
            sv_t, bv_t = call("POST", f"/confirmations/{cid}/valider", {"empreinte": carte_t["empreinte"]}, cookie=adm_cookie)
            show("TOCTOU situation_modifiee bloque le clic (409)", sv_t == 409, f"{sv_t} {bv_t}")

        # Test TOCTOU renommage en cascade sur 'types' : nombre d'actifs change entre simulation et clic -> 409
        if kind == "types":
            s_tc, sim_casc = call("PUT", f"/v1/parametres/types/{item_id}?dry_run=true",
                                  {"nom": "ZZ1A_types_casc", "actif": True}, bearer=tok_ass, delegation=deleg_it)
            assert s_tc == 200 and sim_casc["mis_a_jour"] == 0
            cid_c = sim_casc["confirmation"]["id"]
            _, carte_c = call("GET", f"/confirmations/{cid_c}", cookie=adm_cookie)
            with Session(engine) as sdb:
                a_tmp = Asset(type=f"ZZ1A_{kind}_1", marque="ZZ1A_M", modele="ZZ1A_X",
                              numero_serie="ZZ1A-SN-CASC", entite_id=ent_id)
                sdb.add(a_tmp)
                sdb.commit()
                a_tmp_id = a_tmp.id
            # Suppression d'un type encore utilise -> 409
            s_u409, _ = call("DELETE", f"/v1/parametres/types/{item_id}?dry_run=true", bearer=tok_ass, delegation=deleg_it)
            show("DELETE /v1/parametres/types encore utilise -> 409", s_u409 == 409, s_u409)
            # Le clic de renommage doit echouer 409 car mis_a_jour est passe de 0 a 1
            sv_c, bv_c = call("POST", f"/confirmations/{cid_c}/valider", {"empreinte": carte_c["empreinte"]}, cookie=adm_cookie)
            show("TOCTOU renommage cascade (mis_a_jour change) -> 409", sv_c == 409, f"{sv_c} {bv_c}")
            with Session(engine) as sdb:
                obj_tmp = sdb.get(Asset, a_tmp_id)
                if obj_tmp:
                    sdb.delete(obj_tmp)
                    sdb.commit()

        s, su = call("PUT", f"/v1/parametres/{kind}/{item_id}?dry_run=true", {"nom": f"ZZ1A_{kind}_2", "actif": True},
                     bearer=tok_ass, delegation=deleg_it)
        show(f"PUT /v1/parametres/{kind} dry_run", s == 200 and su["nom"] == f"ZZ1A_{kind}_2", su)
        valider_conf(adm_cookie, su["confirmation"]["id"], tok_ass, deleg_it)

        if kind == "categories-besoin":
            s, sg = call("PUT", f"/v1/parametres/categories-besoin/{item_id}/gammes?dry_run=true",
                         {"gammes": ["Standard", "Pro"]}, bearer=tok_ass, delegation=deleg_it)
            show("PUT categories-besoin gammes dry_run", s == 200 and sg["gammes"] == ["Standard", "Pro"], sg)
            valider_conf(adm_cookie, sg["confirmation"]["id"], tok_ass, deleg_it)

        # Pour 'types', on teste les couts (dont 3 decimales -> 422) et TOCTOU suppression avec cout ajoute
        if kind == "types":
            s_dec, _ = call("PUT", "/v1/parametres/couts?dry_run=true",
                            {"type": f"ZZ1A_{kind}_2", "montant": 0.125}, bearer=tok_ass, delegation=deleg_it)
            show("PUT /v1/parametres/couts 3 decimales -> 422", s_dec == 422, s_dec)

            s, scout = call("PUT", "/v1/parametres/couts?dry_run=true",
                            {"type": f"ZZ1A_{kind}_2", "montant": 950.5}, bearer=tok_ass, delegation=deleg_it)
            show("PUT /v1/parametres/couts creation dry_run", s == 200 and scout["resultat"] == "cree", scout)
            vcout, _ = valider_conf(adm_cookie, scout["confirmation"]["id"], tok_ass, deleg_it)
            cout_id = int(vcout["reference"])

            s, scout2 = call("PUT", "/v1/parametres/couts?dry_run=true",
                             {"type": f"ZZ1A_{kind}_2", "montant": 1100}, bearer=tok_ass, delegation=deleg_it)
            show("PUT /v1/parametres/couts maj dry_run", s == 200 and scout2["resultat"] == "modifie", scout2)
            valider_conf(adm_cookie, scout2["confirmation"]["id"], tok_ass, deleg_it)

            s, sdcout = call("DELETE", f"/v1/parametres/couts/{cout_id}?dry_run=true", bearer=tok_ass, delegation=deleg_it)
            show("DELETE /v1/parametres/couts dry_run", s == 200 and sdcout["resultat"] == "supprime", sdcout)
            valider_conf(adm_cookie, sdcout["confirmation"]["id"], tok_ass, deleg_it)

            # Simuler suppression du type (0 cout), puis ajouter un cout a l'ecran -> clic 409 situation_modifiee
            s_sd0, sim_sd0 = call("DELETE", f"/v1/parametres/types/{item_id}?dry_run=true",
                                  bearer=tok_ass, delegation=deleg_it)
            assert s_sd0 == 200 and sim_sd0["couts_supprimes"] == 0
            cid_sd0 = sim_sd0["confirmation"]["id"]
            _, carte_sd0 = call("GET", f"/confirmations/{cid_sd0}", cookie=adm_cookie)
            champs_sd0 = {r["champ"]: r["valeur"] for r in carte_sd0["recapitulatif"]}
            show("Carte liste_suppression type montre couts_supprimes", champs_sd0.get("couts_supprimes") == "0", champs_sd0)
            s_cadd, cadd = call("PUT", "/parametres/couts", {"type": f"ZZ1A_{kind}_2", "montant": 500}, cookie=adm_cookie)
            assert s_cadd == 200
            sv_sd0, bv_sd0 = call("POST", f"/confirmations/{cid_sd0}/valider", {"empreinte": carte_sd0["empreinte"]},
                                  cookie=adm_cookie)
            show("TOCTOU suppression type (cout ajoute entre-temps) -> 409", sv_sd0 == 409, f"{sv_sd0} {bv_sd0}")
            # Re-simuler avec 1 cout et verifier que la carte affiche 1 avant de supprimer
            s_sd1, sim_sd1 = call("DELETE", f"/v1/parametres/types/{item_id}?dry_run=true",
                                  bearer=tok_ass, delegation=deleg_it)
            show("DELETE /v1/parametres/types annonce couts_supprimes=1",
                 s_sd1 == 200 and sim_sd1["couts_supprimes"] == 1, sim_sd1)
            valider_conf(adm_cookie, sim_sd1["confirmation"]["id"], tok_ass, deleg_it)
            continue

        s, sd = call("DELETE", f"/v1/parametres/{kind}/{item_id}?dry_run=true", bearer=tok_ass, delegation=deleg_it)
        show(f"DELETE /v1/parametres/{kind} dry_run", s == 200 and sd["resultat"] == "supprime", sd)
        valider_conf(adm_cookie, sd["confirmation"]["id"], tok_ass, deleg_it)

    # 7. Fusions marques et modeles (parametrage_fusion, 0c) + outil dry_run + TOCTOU fusion + double espace
    s, _ = call("POST", "/v1/parametres/marques/fusion", {"sources": ["ZZ1A_BR_OLD"], "cible": "ZZ1A_BR_NEW"}, bearer=tok_outil)
    show("POST fusion marques outil -> 403", s == 403, s)
    s, _ = call("POST", "/v1/parametres/marques/fusion?dry_run=true",
                {"sources": ["ZZ1A_BR_OLD"], "cible": "ZZ1A_BR_NEW"}, bearer=tok_outil)
    show("POST fusion marques outil avec dry_run -> 403", s == 403, s)

    # TOCTOU fusion : nombre de materiels change entre simulation et clic -> 409
    s, sfm_t = call("POST", "/v1/parametres/marques/fusion?dry_run=true",
                    {"sources": ["ZZ1A_BR_OLD"], "cible": "ZZ1A_BR_NEW"}, bearer=tok_ass, delegation=deleg_it)
    assert s == 200 and sfm_t["materiels"] == 1
    cid_ft = sfm_t["confirmation"]["id"]
    _, carte_ft = call("GET", f"/confirmations/{cid_ft}", cookie=adm_cookie)
    with Session(engine) as sdb:
        a_ft = Asset(type="Ordinateur portable", marque="ZZ1A_BR_OLD", modele="ZZ1A_M_OLD",
                     numero_serie="ZZ1A-SN-FTOCTOU", entite_id=ent_id)
        sdb.add(a_ft)
        sdb.commit()
        a_ft_id = a_ft.id
    sv_ft, bv_ft = call("POST", f"/confirmations/{cid_ft}/valider", {"empreinte": carte_ft["empreinte"]}, cookie=adm_cookie)
    show("TOCTOU fusion marques (nb materiels change) -> 409", sv_ft == 409, f"{sv_ft} {bv_ft}")
    with Session(engine) as sdb:
        obj_ft = sdb.get(Asset, a_ft_id)
        if obj_ft:
            sdb.delete(obj_ft)
            sdb.commit()

    # Source avec double espace (non ecrasee par normaliser)
    with Session(engine) as sdb:
        a_sp = Asset(type="Ordinateur portable", marque="ZZ1A_SP  ", modele="ZZ1A_M_SP",
                     numero_serie="ZZ1A-SN-SP", entite_id=ent_id)
        sdb.add(a_sp)
        sdb.commit()
    s_sp, sim_sp = call("POST", "/v1/parametres/marques/fusion?dry_run=true",
                        {"sources": ["ZZ1A_SP  "], "cible": "ZZ1A_SP"}, bearer=tok_ass, delegation=deleg_it)
    show("Fusion source avec doubles espaces preservee (1 materiel)",
         s_sp == 200 and sim_sp["materiels"] == 1 and sim_sp["sources"] == ["ZZ1A_SP  "], sim_sp)
    valider_conf(adm_cookie, sim_sp["confirmation"]["id"], tok_ass, deleg_it)

    s, sfm = call("POST", "/v1/parametres/marques/fusion?dry_run=true",
                  {"sources": ["ZZ1A_BR_OLD"], "cible": "ZZ1A_BR_NEW"}, bearer=tok_ass, delegation=deleg_it)
    show("POST fusion marques dry_run (1 materiel)", s == 200 and sfm["materiels"] == 1 and "confirmation" in sfm, sfm)
    valider_conf(adm_cookie, sfm["confirmation"]["id"], tok_ass, deleg_it)

    # Fusion modeles sur la marque fusionnee ZZ1A_BR_NEW
    s, sfmod = call("POST", "/v1/parametres/modeles/fusion?dry_run=true",
                    {"marque": "ZZ1A_BR_NEW", "sources": ["ZZ1A_M_OLD"], "cible": "ZZ1A_M_NEW"},
                    bearer=tok_ass, delegation=deleg_it)
    show("POST fusion modeles dry_run (1 materiel)", s == 200 and sfmod["materiels"] == 1 and "confirmation" in sfmod, sfmod)
    valider_conf(adm_cookie, sfmod["confirmation"]["id"], tok_ass, deleg_it)

    s, md_apres = call("GET", "/v1/parametres/modeles?marque=" + urllib.parse.quote("ZZ1A_BR_NEW"), bearer=tok_ro)
    show("Fusion marques + modeles effective (2 materiels sur ZZ1A_M_NEW)",
         s == 200 and any(r["nom"] == "ZZ1A_M_NEW" and r["count"] == 2 for r in md_apres), md_apres)

    # 8. Role retire entre simulation et clic -> 403
    sit2, acc_it2 = call("POST", "/auth/accounts", {"username": "sec_1a_it2", "password": PW, "role": "informatique"},
                         cookie=adm_cookie)
    assert sit2 in (200, 201), f"compte it2: {sit2} {acc_it2}"
    it2_cookie = login("sec_1a_it2", PW)
    assert it2_cookie, "login it2 echoue"
    _, deleg_it2 = creer_delegation(it2_cookie, id_ass)
    s_rr, sim_rr = call("POST", "/v1/parametres/services?dry_run=true", {"nom": "ZZ1A_RoleRetire", "actif": True},
                        bearer=tok_ass, delegation=deleg_it2)
    assert s_rr == 200
    cid_rr = sim_rr["confirmation"]["id"]
    _, carte_rr = call("GET", f"/confirmations/{cid_rr}", cookie=it2_cookie)
    # Retrogradation du compte en RH avant le clic (sans revoquer son token_epoch : on passe directement par la base
    # ou par PUT /auth/accounts qui change le role ; si token_epoch change, la session est fermee -> 409, donc on verifie
    # aussi le controle de role en retrogradant le role seul en base pour isoler droit_retire -> 403)
    with Session(engine) as sdb:
        acc_obj = sdb.get(Account, acc_it2["id"])
        acc_obj.role = "rh"
        sdb.add(acc_obj)
        sdb.commit()
    sv_rr, bv_rr = call("POST", f"/confirmations/{cid_rr}/valider", {"empreinte": carte_rr["empreinte"]}, cookie=it2_cookie)
    show("Role retire entre simulation et clic -> 403", sv_rr == 403, f"{sv_rr} {bv_rr}")

    # 9. Audit trace : cible reelle et detail complet au clic de fusion (jamais catalogues/0)
    with Session(engine) as s:
        audits = s.exec(select(AuditLog).where(AuditLog.actor == "api:ZZ1A_Ass")).all()
        show("Journal d'audit rempli pour les actions parametrage", len(audits) >= 10, len(audits))
        fusions = [a for a in audits if a.action == "api_fusion_marques" and a.confirme_par == ADMIN]
        show("Audit clic fusion : action api_fusion_marques, cible catalogue/marques, detail sources/cible",
             bool(fusions) and all(a.target == "catalogue/marques" and "ZZ1A_BR_NEW" in (a.detail or "")
                                   and "materiel(s)" in (a.detail or "") for a in fusions if "ZZ1A_BR_OLD" in (a.detail or "")),
             [(a.action, a.target, a.detail) for a in fusions[:3]])

    nettoyer()
    print(f"RESULTAT: {fails} echec(s)")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
