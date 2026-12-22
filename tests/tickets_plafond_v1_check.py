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

"""Plafond de creations de tickets par jeton (lot 1 anti-hameconnage de masse, A3) : PUT /v1/tickets/{id_externe}.

Valeur par defaut verifiee : 60 creations par heure sur le canal email, pas de plafond sur le canal api. Verifie le refus 429
avec Retry-After, un autre jeton non touche, le rejeu d'un id_externe deja cree (ni compte ni refuse), la simulation, la fenetre
glissante, l'absence de ticket laisse par un refus, la simultaneite (jamais plus de 60 creations), l'unique ligne d'audit par heure
et l'absence de donnee personnelle dans la reponse et dans l'audit, ainsi que les refus 401 et 403.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kiktest-api python - < tests/tickets_plafond_v1_check.py

Donnees fictives marquees ZZPT (nettoyage en fin de passage et par tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue.
"""
import itertools
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from datetime import timedelta

sys.path.insert(0, "/app")

from sqlalchemy import delete, update  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.db import engine  # noqa: E402
from app.models import ApiToken, ApiTokenScope, Entite, ExternalLink, Ticket, User, utcnow  # noqa: E402

BASE = os.environ.get("TEST_BASE_URL", "http://127.0.0.1:8000")
ADMIN_USER = os.environ["TEST_ADMIN_USER"]
ADMIN_PASS = os.environ["TEST_ADMIN_PASSWORD"]
PLAFOND = 60
TITRE_SECRET = "ZZPT objet confidentiel du mail"
ok_count = 0
fail_count = 0


def show(label, cond, detail=""):
    global ok_count, fail_count
    if cond:
        ok_count += 1
        print(f"PASS  {label}")
    else:
        fail_count += 1
        print(f"FAIL  {label} -- {str(detail)[:300]}")


def appel(methode, chemin, corps=None, jeton=None):
    donnees = json.dumps(corps).encode("utf-8") if corps is not None else None
    entetes = {"Content-Type": "application/json"} if corps is not None else {}
    if jeton:
        entetes["Authorization"] = f"Bearer {jeton}"
    req = urllib.request.Request(BASE + chemin, data=donnees, headers=entetes, method=methode)
    try:
        with urllib.request.urlopen(req, timeout=30) as rep:
            brut = rep.read()
            return rep.status, (json.loads(brut) if brut else None), {k.lower(): v for k, v in rep.headers.items()}
    except urllib.error.HTTPError as err:
        brut = err.read()
        try:
            return err.code, (json.loads(brut) if brut else None), {k.lower(): v for k, v in err.headers.items()}
        except ValueError:
            return err.code, brut.decode("utf-8", "replace"), {k.lower(): v for k, v in err.headers.items()}


def connexion(nom, mdp):
    statut, corps, _ = appel("POST", "/auth/login", {"username": nom, "password": mdp})
    assert statut == 200, (statut, corps)
    return corps["access_token"]


def creer_jeton(admin, nom, source, droits, entite_id):
    statut, corps, _ = appel("POST", "/integrations/tokens", {
        "nom": nom, "source": source, "droits": droits, "portee_globale": False, "entites": [entite_id], "jours": 30,
    }, admin)
    assert statut in (200, 201), (statut, corps)
    return corps["jeton"]


# Plusieurs salaries a tour de role : sous le plafond par expediteur (20 par heure). Sans demandeur, le ticket releverait du
# plafond des expediteurs inconnus (mail_expediteur_inconnu_check.py).
NB_SALARIES = 30
tour = itertools.count()


def put_ticket(jeton, id_externe, canal="email", dry_run=False, titre=None):
    chemin = f"/v1/tickets/{id_externe}" + ("?dry_run=true" if dry_run else "")
    return appel("PUT", chemin, {
        "nature_code": "autre", "titre": titre or f"ZZPT ticket {id_externe}", "canal": canal, "entite_code": "ZZPT",
        "demandeur_matricule": f"ZZPT-S{next(tour) % NB_SALARIES}",
    }, jeton)


def nettoyer():
    with Session(engine) as s:
        jetons = select(ApiToken.id).where(ApiToken.nom.startswith("ZZPT"))
        tickets = select(ExternalLink.kikan_id).where(ExternalLink.systeme.startswith("zzpt_"), ExternalLink.objet == "ticket")
        s.exec(delete(Ticket).where(Ticket.id.in_(tickets)))
        s.exec(delete(ExternalLink).where(ExternalLink.systeme.startswith("zzpt_")))
        s.exec(delete(ApiTokenScope).where(ApiTokenScope.token_id.in_(jetons)))
        s.exec(delete(User).where(User.matricule.startswith("ZZPT-")))
        s.exec(delete(ApiToken).where(ApiToken.nom.startswith("ZZPT")))
        s.exec(delete(Entite).where(Entite.code == "ZZPT"))
        s.commit()


def fenetre_campagne(admin, heures):
    """Regroupement des mails identiques (lot 2) : desactive par defaut ; rend la valeur d'avant."""
    _, courant, _ = appel("GET", "/parametres/tickets", jeton=admin)
    appel("PUT", "/parametres/tickets", {"cloture_auto_jours": courant["cloture_auto_jours"], "campagne_fenetre_heures": heures}, admin)
    return courant.get("campagne_fenetre_heures", 0)


def nombre_tickets(systeme, canal="email"):
    with Session(engine) as s:
        return len(s.exec(
            select(Ticket.id).join(ExternalLink, (ExternalLink.kikan_id == Ticket.id) & (ExternalLink.objet == "ticket"))
            .where(ExternalLink.systeme == systeme, Ticket.canal == canal)
        ).all())


def main():
    nettoyer()
    admin = connexion(ADMIN_USER, ADMIN_PASS)
    fenetre_initiale = fenetre_campagne(admin, 24)
    try:
        essais(admin)
    finally:
        fenetre_campagne(admin, fenetre_initiale)
        nettoyer()
    print(f"\n{ok_count} PASS, {fail_count} FAIL")
    sys.exit(1 if fail_count else 0)


def essais(admin):
    statut, ent, _ = appel("POST", "/entites", {"code": "ZZPT", "nom": "ZZPT Entite fictive"}, admin)
    assert statut in (200, 201), ent
    statut, salarie, _ = appel("POST", "/users", {"matricule": "ZZPT-001", "nom": "ZZPT_Dupont", "prenom": "Alice",
                                                     "email": "alice.zzpt@exemple.test", "entite_id": ent["id"]}, admin)
    assert statut in (200, 201), salarie
    for i in range(NB_SALARIES):
        statut, autre, _ = appel("POST", "/users", {"matricule": f"ZZPT-S{i}", "nom": "ZZPT_Martin", "prenom": f"N{i}",
                                                    "email": f"s{i}.zzpt@exemple.test", "entite_id": ent["id"]}, admin)
        assert statut in (200, 201), autre
    droits = ["tickets_lecture", "tickets_ecriture"]
    jeton_a = creer_jeton(admin, "ZZPT A", "zzpt_a", droits, ent["id"])
    jeton_b = creer_jeton(admin, "ZZPT B", "zzpt_b", droits, ent["id"])
    jeton_lecture = creer_jeton(admin, "ZZPT lecture", "zzpt_l", ["tickets_lecture"], ent["id"])

    print(f"== Jusqu'au plafond de {PLAFOND} creations par heure (canal email) ==")
    # Les 5 premiers mails sont identiques (meme objet, meme salarie, meme nature) : le seuil de campagne (5) est atteint,
    # le suivant sera regroupe (lot 2 bis). Les autres ont chacun un objet distinct.
    SEUIL_CAMPAGNE = 5
    codes = [appel("PUT", f"/v1/tickets/zzpt-a-{i}", {"nature_code": "autre", "titre": TITRE_SECRET, "canal": "email",
                                                       "demandeur_email": "alice.zzpt@exemple.test"}, jeton_a)[0]
             for i in range(SEUIL_CAMPAGNE)]
    codes += [put_ticket(jeton_a, f"zzpt-a-{i}")[0] for i in range(SEUIL_CAMPAGNE, PLAFOND)]
    show(f"les {PLAFOND} premieres creations par email passent", all(c in (200, 201) for c in codes), set(codes))
    show(f"{PLAFOND} tickets crees en base pour ce jeton", nombre_tickets("zzpt_a") == PLAFOND, nombre_tickets("zzpt_a"))

    print("== Au-dela du plafond ==")
    statut, corps, entetes = put_ticket(jeton_a, "zzpt-a-nouveau")
    attente = int(entetes.get("retry-after", "0") or 0)
    show("la creation suivante est refusee : 429", statut == 429, (statut, corps))
    show("Retry-After en secondes, de 1 a 3600 (la plus ancienne creation sort dans environ une heure)", 3500 <= attente <= 3600, entetes)
    show("le message ne cite ni titre, ni adresse, ni contenu de mail", TITRE_SECRET not in json.dumps(corps) and "exemple" not in json.dumps(corps), corps)
    show("le refus ne laisse aucun ticket (toujours 60, jamais 61)", nombre_tickets("zzpt_a") == PLAFOND, nombre_tickets("zzpt_a"))
    statut, corps, _ = put_ticket(jeton_a, "zzpt-a-simulation", dry_run=True)
    show("une simulation (dry_run) est refusee de la meme facon : 429", statut == 429, (statut, corps))
    statut, corps, _ = appel("PUT", "/v1/tickets/zzpt-a-hors", {"nature_code": "autre", "titre": "ZZPT hors perimetre", "canal": "email",
                                                                "entite_code": "ZZPT-INEXISTANTE"}, jeton_a)
    show("a plafond atteint, une entite introuvable reste un 404 (les controles de perimetre passent avant le plafond)", statut == 404, (statut, corps))

    statut, corps, _ = appel("PUT", "/v1/tickets/zzpt-a-campagne", {"nature_code": "autre", "titre": TITRE_SECRET, "canal": "email",
                                                                    "demandeur_email": "alice.zzpt@exemple.test"}, jeton_a)
    show("a plafond atteint, un mail identique a une campagne ouverte est regroupe (aucun ticket cree) : ni compte ni refuse",
         statut == 200 and corps.get("resultat") == "modifie" and nombre_tickets("zzpt_a") == PLAFOND, (statut, corps, nombre_tickets("zzpt_a")))

    print("== Rejeu d'un id_externe deja cree : ni compte, ni refuse ==")
    statut, corps, _ = put_ticket(jeton_a, "zzpt-a-0", titre=TITRE_SECRET)
    show("rejeu a plafond atteint : 200 inchange (rien n'est cree, rien n'est refuse)", statut == 200 and corps.get("resultat") == "inchange", (statut, corps))
    show("le rejeu n'a pas change le nombre de tickets", nombre_tickets("zzpt_a") == PLAFOND, nombre_tickets("zzpt_a"))

    print("== Autres jetons et autre canal non touches ==")
    statut, corps, _ = put_ticket(jeton_b, "zzpt-b-0")
    show("un autre jeton (autre source) cree normalement (resultat cree)", statut == 200 and corps.get("resultat") == "cree", (statut, corps))
    statut, corps, _ = put_ticket(jeton_b, "zzpt-b-sim", dry_run=True)
    show("sa simulation passe (200, simulation) et ne compte pas", statut == 200 and corps.get("simulation") is True, (statut, corps))
    show("le jeton B n'a que sa creation (la simulation n'a rien cree)", nombre_tickets("zzpt_b") == 1, nombre_tickets("zzpt_b"))
    statut, corps, _ = put_ticket(jeton_a, "zzpt-a-api", canal="api")
    show("le canal api du jeton plafonne n'est pas plafonne par defaut (resultat cree)", statut == 200 and corps.get("resultat") == "cree", (statut, corps))

    print("== Fenetre glissante ==")
    with Session(engine) as s:
        anciens = select(Ticket.id).join(ExternalLink, (ExternalLink.kikan_id == Ticket.id) & (ExternalLink.objet == "ticket")).where(
            ExternalLink.systeme == "zzpt_a", ExternalLink.externe_id.in_(["zzpt-a-1", "zzpt-a-2"]))
        s.exec(update(Ticket).where(Ticket.id.in_(anciens)).values(cree_le=utcnow() - timedelta(hours=2)))
        s.commit()
    codes = [put_ticket(jeton_a, f"zzpt-a-apres-{i}")[0] for i in range(3)]
    show("deux creations de plus de 2 h liberent deux places : deux passent, la troisieme est refusee", codes == [200, 200, 429], codes)

    print("== Simultaneite : jamais plus de 60 creations ==")
    resultats = []
    verrou = threading.Lock()

    def tache(debut):
        for i in range(debut, debut + 8):
            code = put_ticket(jeton_b, f"zzpt-b-par-{i}")[0]
            with verrou:
                resultats.append(code)

    fils = [threading.Thread(target=tache, args=(k * 8,)) for k in range(10)]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    show("80 creations simultanees : exactement 59 creees (60 moins la premiere) et 21 refusees",
         sorted(set(resultats)) == [200, 429] and resultats.count(200) == PLAFOND - 1 and resultats.count(429) == 80 - (PLAFOND - 1),
         {c: resultats.count(c) for c in set(resultats)})
    show("le jeton B a exactement 60 tickets en base", nombre_tickets("zzpt_b") == PLAFOND, nombre_tickets("zzpt_b"))

    print("== Journal d'audit ==")
    statut, journal, _ = appel("GET", "/audit?action=ticket_creation_plafond_refusee&limit=200", jeton=admin)
    lignes = journal if isinstance(journal, list) else (journal or {}).get("items", [])
    with Session(engine) as s:
        ids_jetons = {str(i) for i in s.exec(select(ApiToken.id).where(ApiToken.nom.in_(["ZZPT A", "ZZPT B"]))).all()}
    lignes = [x for x in lignes if x.get("target") in ids_jetons]  # le journal garde les lignes des passages precedents
    show("une seule ligne d'audit par jeton malgre une vingtaine de refus (deux jetons, deux lignes)", len(lignes) == 2 and {x.get("target") for x in lignes} == ids_jetons, [x.get("target") for x in lignes])
    brut = json.dumps(lignes)
    show("aucune adresse, aucun titre, aucun contenu de mail dans l'audit", TITRE_SECRET not in brut and "exemple" not in brut and "ZZPT ticket" not in brut, brut[:200])
    show("la ligne porte le canal et le plafond, statut 429", all("canal=email" in (x.get("detail") or "") and "plafond=60" in (x.get("detail") or "") and x.get("status") == 429 for x in lignes), lignes[:2])

    print("== Droits ==")
    statut, _, _ = put_ticket(jeton_lecture, "zzpt-l-0")
    show("jeton sans tickets_ecriture : 403", statut == 403, statut)
    statut, _, _ = put_ticket("kik_inconnu", "zzpt-x-0")
    show("jeton inconnu : 401", statut == 401, statut)
    statut, _, _ = put_ticket(None, "zzpt-x-1")
    show("sans jeton : 401", statut == 401, statut)



main()
