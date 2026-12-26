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

"""Suspicion de securite comptee dans \u00ab Securite a qualifier \u00bb (lot 1 anti-hameconnage de masse) : PUT /v1/tickets/{id_externe}.

Criteres verifies (GIVEN / WHEN / THEN) :
  C1  un jeton outil (canal email) pose une suspicion a la creation : ticket cree, niveau_securite reste \u00ab aucun \u00bb, aucun dossier de
      securite, ticket lisible (non masque), compteur +1 ; la meme chose pour \u00ab vol \u00bb ; \u00ab aucune \u00bb ne compte pas.
  C2  la suspicion est refusee hors canal email (422), hors liste fermee (422), et n'est jamais comptee par une simulation.
  C3  un ticket deja signale (signaler_securite) compte une seule fois ; sa suspicion est vide.
  C4  le rejeu d'un id_externe ne modifie pas la suspicion (ni effacement, ni changement) : un jeton outil ne l'efface pas.
  C5  campagne : le parent compte une fois, quel que soit le nombre de mails regroupes ; un mail suspect rejoignant un parent sans
      suspicion la lui donne (le compteur ne monte alors qu'une fois).
  C6  droits : seule l'informatique efface (DELETE /tickets/{id}/securite/suspicion) ; demandeur, rh, lecture et jeton : refus ; ticket
      inconnu : 404 ; l'effacement est idempotent ; le salarie ne voit jamais la suspicion.
  C7  qualifier le ticket (signale puis sans suite) remplace la suspicion ; un ticket annule ne compte plus.
  C8  le compteur /v1/tickets/compteurs respecte le perimetre du jeton ; la liste filtre par suspicion_securite (informatique).
  C11 filtre Suspicion de la liste (active, phishing, vol, ecartee) : 422 hors liste fermee, le salarie l'ignore (reponse identique) et n'a pas la recherche (404).
  C12 passage en signale par une modification du ticket (nature de securite) : la suspicion est effacee (aucune), l'audit garde la valeur
      precedente ; une modification sans effet sur le niveau la laisse ; salarie, rh, lecture : refus ; meme regle par PUT /v1.
  C13 qualification : l'ancienne suspicion est tracee (ticket_suspicion_effacee), une seule fois, pas quand elle etait deja aucune ; refus de
      droits et d'etat sans trace.
  C14 migration 0044 : les tickets qualifies (signale, incident, sans suite) perdent leur suspicion active, avec une entree d'audit chainee
      par ticket (acteur systeme) ; ecartee et non qualifies intacts ; chaine d'audit valide ; rejouable ; retour arriere sans effet.
  C9  l'audit de creation porte la suspicion, sans adresse ni titre ; refus 401 et 403.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kiktest-api python - < tests/tickets_suspicion_check.py

Donnees fictives marquees ZZSU (nettoyage en fin de passage). Code de sortie 1 si un test echoue.
"""
import itertools
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, "/app")

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import delete, text, update  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import audit_chaine  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import (  # noqa: E402
    Account, ApiToken, ApiTokenScope, AuditAttente, AuditLog, Entite, ExternalLink, Ticket, TicketSecurityDetail, User,
)


def attendre_file_vide(secondes=10):
    fin = time.monotonic() + secondes
    while time.monotonic() < fin:
        with Session(engine) as s:
            if s.exec(select(AuditAttente.id)).first() is None:
                return
        time.sleep(0.2)

BASE = os.environ.get("TEST_BASE_URL", "http://127.0.0.1:8000")
ADMIN_USER = os.environ["TEST_ADMIN_USER"]
ADMIN_PASS = os.environ["TEST_ADMIN_PASSWORD"]
MDP = "TestPassword123!"
ADRESSE = "alice.zzsu@exemple.test"
TITRE = "ZZSU objet confidentiel du mail"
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
            return rep.status, (json.loads(brut) if brut else None)
    except urllib.error.HTTPError as err:
        brut = err.read()
        try:
            return err.code, (json.loads(brut) if brut else None)
        except ValueError:
            return err.code, brut.decode("utf-8", "replace")


def connexion(nom, mdp):
    statut, corps = appel("POST", "/auth/login", {"username": nom, "password": mdp})
    assert statut == 200, (statut, corps)
    return corps["access_token"]


def creer_jeton(admin, nom, source, droits, entite_id):
    statut, corps = appel("POST", "/integrations/tokens", {
        "nom": nom, "source": source, "droits": droits, "portee_globale": False, "entites": [entite_id], "jours": 30,
    }, admin)
    assert statut in (200, 201), (statut, corps)
    return corps["jeton"]


def nettoyer():
    with Session(engine) as s:
        entites = select(Entite.id).where(Entite.code.in_(["ZZSU", "ZZSU2"]))
        tickets = select(Ticket.id).where(Ticket.entite_id.in_(entites))
        jetons = select(ApiToken.id).where(ApiToken.nom.startswith("ZZSU"))
        utilisateurs = select(User.id).where(User.matricule.startswith("ZZSU-"))
        s.exec(delete(TicketSecurityDetail).where(TicketSecurityDetail.ticket_id.in_(tickets)))
        s.exec(delete(ExternalLink).where(ExternalLink.systeme.startswith("zzsu_")))
        s.exec(delete(Ticket).where(Ticket.entite_id.in_(entites)))
        s.exec(delete(ApiTokenScope).where(ApiTokenScope.token_id.in_(jetons)))
        s.exec(delete(ApiToken).where(ApiToken.nom.startswith("ZZSU")))
        s.exec(delete(Account).where((Account.user_id.in_(utilisateurs)) | (Account.username.startswith("zzsu_"))))
        s.exec(delete(User).where(User.matricule.startswith("ZZSU-")))
        s.exec(delete(Entite).where(Entite.code.in_(["ZZSU", "ZZSU2"])))
        s.commit()


def reglage_campagne(admin, heures, seuil=None):
    """Regroupement des mails identiques (lots 2 et 2 bis) : fenetre en heures (0 = desactive) et seuil de tickets identiques avant
    de regrouper ; rend les valeurs d'avant."""
    _, courant = appel("GET", "/parametres/tickets", jeton=admin)
    corps = {"cloture_auto_jours": courant["cloture_auto_jours"], "campagne_fenetre_heures": heures}
    if seuil is not None:
        corps["campagne_seuil"] = seuil
    statut, rep = appel("PUT", "/parametres/tickets", corps, admin)
    assert statut == 200, (statut, rep)
    return courant["campagne_fenetre_heures"], courant["campagne_seuil"]


def a_qualifier(admin):
    statut, corps = appel("GET", "/tickets/compteurs", jeton=admin)
    assert statut == 200, (statut, corps)
    return corps["securite_a_qualifier"]


def a_qualifier_v1(jeton):
    statut, corps = appel("GET", "/v1/tickets/compteurs", jeton=jeton)
    assert statut == 200, (statut, corps)
    return corps["securite_a_qualifier"]


NB_SALARIES = 5
tour = itertools.count()


def mail(jeton, id_externe, suspicion=None, titre=None, canal="email", dry_run=False, extra=None):
    corps = {"nature_code": "autre", "titre": titre or f"ZZSU ticket {id_externe}", "canal": canal, "entite_code": "ZZSU"}
    if suspicion is not None:
        corps["suspicion_securite"] = suspicion
    corps.update(extra or {})
    # Sans demandeur le mail releverait du plafond des expediteurs inconnus (20 par heure) : salaries fictifs a tour de role.
    if canal == "email" and "demandeur_email" not in corps and corps["entite_code"] == "ZZSU":
        corps["demandeur_matricule"] = f"ZZSU-S{next(tour) % NB_SALARIES}"
    return appel("PUT", f"/v1/tickets/{id_externe}" + ("?dry_run=true" if dry_run else ""), corps, jeton)


def traces_suspicion(reference):
    with Session(engine) as s:
        lignes = s.exec(select(AuditLog).where(AuditLog.action == "ticket_suspicion_effacee", AuditLog.target == reference).order_by(AuditLog.id)).all()
    return [l.detail for l in lignes]


def fiche(admin, ticket_id):
    statut, corps = appel("GET", f"/tickets/{ticket_id}", jeton=admin)
    assert statut == 200, (statut, corps)
    return corps


def main():
    nettoyer()
    admin = connexion(ADMIN_USER, ADMIN_PASS)
    fenetre_initiale, seuil_initial = reglage_campagne(admin, 0)  # regroupement desactive, sauf dans les blocs campagne
    try:
        essais(admin)
    finally:
        reglage_campagne(admin, fenetre_initiale, seuil_initial)
        nettoyer()
    print(f"\n{ok_count} PASS, {fail_count} FAIL")
    sys.exit(1 if fail_count else 0)


def essais(admin):
    statut, ent = appel("POST", "/entites", {"code": "ZZSU", "nom": "ZZSU Entite fictive"}, admin)
    assert statut in (200, 201), ent
    statut, ent2 = appel("POST", "/entites", {"code": "ZZSU2", "nom": "ZZSU2 Autre entite"}, admin)
    assert statut in (200, 201), ent2
    statut, salarie = appel("POST", "/users", {"matricule": "ZZSU-001", "nom": "ZZSU_Dupont", "prenom": "Alice",
                                               "email": ADRESSE, "entite_id": ent["id"]}, admin)
    assert statut in (200, 201), salarie
    for i in range(NB_SALARIES):
        statut, autre = appel("POST", "/users", {"matricule": f"ZZSU-S{i}", "nom": "ZZSU_Martin", "prenom": f"N{i}",
                                                 "email": f"s{i}.zzsu@exemple.test", "entite_id": ent["id"]}, admin)
        assert statut in (200, 201), autre
    for nom, role in (("zzsu_rh", "rh"), ("zzsu_lec", "lecture")):
        appel("POST", "/auth/accounts", {"username": nom, "password": MDP, "role": role}, admin)
    jeton_rh, jeton_lec = connexion("zzsu_rh", MDP), connexion("zzsu_lec", MDP)
    _, prov = appel("POST", f"/users/{salarie['id']}/compte-demandeur", {"mode": "mot_de_passe"}, admin)
    provisoire = connexion(prov["username"], prov["mot_de_passe_provisoire"])
    _, changement = appel("POST", "/auth/change-password", {
        "old_password": prov["mot_de_passe_provisoire"], "new_password": "MotDePasseAlice2026!"}, provisoire)
    demandeur = changement["access_token"]

    droits = ["tickets_lecture", "tickets_ecriture"]
    outil = creer_jeton(admin, "ZZSU outil", "zzsu_a", droits, ent["id"])
    with Session(engine) as s:
        outil_id = s.exec(select(ApiToken.id).where(ApiToken.nom == "ZZSU outil").order_by(ApiToken.id.desc())).first()
    compteur = creer_jeton(admin, "ZZSU compteur", "zzsu_c", ["compteurs_tickets_lecture"], ent["id"])
    compteur_autre = creer_jeton(admin, "ZZSU compteur autre entite", "zzsu_d", ["compteurs_tickets_lecture"], ent2["id"])
    lecture_seule = creer_jeton(admin, "ZZSU lecture", "zzsu_l", ["tickets_lecture"], ent["id"])
    courant = a_qualifier(admin)
    show("point de depart : aucun ticket de test ne compte dans le perimetre du jeton", a_qualifier_v1(compteur) == 0, a_qualifier_v1(compteur))

    print("== C1 Un jeton outil pose une suspicion a la creation (canal email) ==")
    statut, rep = mail(outil, "zzsu-1", "phishing", titre=TITRE, extra={"demandeur_email": ADRESSE})
    show("PUT canal email + suspicion phishing : cree (200)", statut == 200 and rep["resultat"] == "cree", (statut, rep))
    t1 = fiche(admin, rep["id"])
    show("le niveau de securite reste \u00ab aucun \u00bb : aucune nature de securite appliquee", t1["niveau_securite"] == "aucun", t1["niveau_securite"])
    show("la fiche porte suspicion_securite = phishing", t1["suspicion_securite"] == "phishing", t1["suspicion_securite"])
    with Session(engine) as s:
        dossier = s.get(TicketSecurityDetail, rep["id"])
    show("aucun dossier de securite n'est cree (pas de qualification, pas de delai de qualification)", dossier is None)
    statut, brut = appel("GET", f"/v1/tickets/{rep['reference']}", jeton=outil)
    show("le ticket reste lisible par un jeton de lecture : ni 404 ni masquage du titre", statut == 200 and brut.get("titre") == TITRE, (statut, brut))
    show("le compteur \u00ab Securite a qualifier \u00bb monte de 1", a_qualifier(admin) == courant + 1, a_qualifier(admin))
    show("compteur exact dans le perimetre d'un jeton /v1 : 1", a_qualifier_v1(compteur) == 1, a_qualifier_v1(compteur))

    statut, rep_vol = mail(outil, "zzsu-2", "vol")
    show("suspicion \u00ab vol \u00bb : cree, compteur +1 (2 au total)", statut == 200 and a_qualifier_v1(compteur) == 2, (statut, rep_vol))
    statut, rep_aucune = mail(outil, "zzsu-3", "aucune")
    show("suspicion \u00ab aucune \u00bb : cree, ne compte pas", statut == 200 and a_qualifier_v1(compteur) == 2, (statut, rep_aucune))
    statut, rep_sans = mail(outil, "zzsu-4")
    show("sans suspicion (client existant) : comportement inchange, ne compte pas",
         statut == 200 and fiche(admin, rep_sans["id"])["suspicion_securite"] == "aucune" and a_qualifier_v1(compteur) == 2, (statut, rep_sans))

    print("== C2 Valeurs et canaux refuses ==")
    statut, rep = mail(outil, "zzsu-api", "phishing", canal="api")
    show("suspicion sur le canal api : 422, rien cree", statut == 422 and a_qualifier_v1(compteur) == 2, (statut, rep))
    statut, rep = mail(outil, "zzsu-invalide", "incident")
    show("valeur hors liste fermee : 422", statut == 422, (statut, rep))
    statut, rep = mail(outil, "zzsu-simulation", "phishing", dry_run=True)
    show("simulation (dry_run) : cree en simulation, ne compte pas", statut == 200 and rep["simulation"] is True and a_qualifier_v1(compteur) == 2, (statut, rep))

    print("== C3 Un ticket deja signale compte une seule fois ==")
    avant = a_qualifier_v1(compteur)
    statut, rep = mail(outil, "zzsu-signale", "phishing", extra={"signaler_securite": True})
    t = fiche(admin, rep["id"])
    show("signaler_securite + suspicion : niveau \u00ab signale \u00bb, suspicion vide", t["niveau_securite"] == "signale" and t["suspicion_securite"] == "aucune", t)
    show("il compte une fois (+1, pas +2)", a_qualifier_v1(compteur) == avant + 1, a_qualifier_v1(compteur))

    print("== C4 Le rejeu ne change pas la suspicion ==")
    avant = a_qualifier_v1(compteur)
    statut, rep = mail(outil, "zzsu-1", "aucune", titre=TITRE, extra={"demandeur_email": ADRESSE})
    show("rejeu avec suspicion \u00ab aucune \u00bb : inchange (le jeton outil n'efface pas)", statut == 200 and rep["resultat"] == "inchange", (statut, rep))
    statut, rep = mail(outil, "zzsu-1", "vol", titre=TITRE, extra={"demandeur_email": ADRESSE, "criticite": "haute"})
    ticket_1 = fiche(admin, t1["id"])
    show("rejeu avec une autre suspicion ou une criticite changee : la suspicion reste \u00ab phishing \u00bb", ticket_1["suspicion_securite"] == "phishing", ticket_1)
    show("le compteur n'a pas bouge", a_qualifier_v1(compteur) == avant, a_qualifier_v1(compteur))

    print("== C6 Droits et effacement ==")
    chemin = f"/tickets/{t1['id']}/securite/suspicion"
    # Le salarie est arrete par le portail (404, comme une route inconnue) ; RH et lecture par la garde de role (403).
    for nom, jeton, attendu in (("salarie (demandeur)", demandeur, 404), ("rh", jeton_rh, 403), ("lecture", jeton_lec, 403)):
        statut, _ = appel("DELETE", chemin, jeton=jeton)
        show(f"effacement par {nom} : {attendu}", statut == attendu, statut)
        statut, _ = appel("GET", "/tickets/compteurs", jeton=jeton)
        show(f"compteurs de securite lus par {nom} : {attendu}", statut == attendu, statut)
    statut, _ = appel("DELETE", chemin)
    show("effacement sans authentification : 401", statut == 401, statut)
    statut, _ = appel("DELETE", chemin, jeton=outil)
    show("effacement avec un jeton outil /v1 : refuse (401 ou 403)", statut in (401, 403), statut)
    statut, _ = appel("POST", f"/v1/tickets/{rep_vol['reference']}/securite/niveau", {"niveau_securite": "signale"}, outil)
    show("qualification par un jeton outil : 403", statut == 403, statut)
    show("la suspicion n'a pas boug\u00e9 apres ces refus", fiche(admin, t1["id"])["suspicion_securite"] == "phishing")
    statut, vue = appel("GET", f"/tickets/{t1['id']}", jeton=demandeur)
    show("le salarie voit son ticket sans aucun champ de suspicion ni de niveau (signalement_securite faux)",
         statut == 200 and "suspicion_securite" not in vue and "niveau_securite" not in vue and vue.get("signalement_securite") is False, (statut, vue))
    statut, liste = appel("GET", "/tickets", jeton=demandeur)
    show("la liste du salarie ne contient aucun champ de suspicion",
         statut == 200 and all("suspicion_securite" not in i for i in liste["items"]), (statut, liste))
    statut, liste = appel("GET", "/tickets?suspicion_securite=phishing", jeton=demandeur)
    show("le salarie ne peut pas filtrer par suspicion (filtre ignore : il garde sa seule liste)",
         statut == 200 and all("suspicion_securite" not in i for i in liste["items"]), statut)
    statut, _ = appel("DELETE", "/tickets/999999999/securite/suspicion", jeton=admin)
    show("ticket inconnu : 404", statut == 404, statut)

    avant = a_qualifier(admin)
    statut, rep = appel("DELETE", chemin, jeton=admin)
    show("l'informatique efface : 200, suspicion ecartee (etat distinct de \u00ab aucune \u00bb), precedente = phishing",
         statut == 200 and rep["suspicion_securite"] == "ecartee" and rep["suspicion_precedente"] == "phishing", (statut, rep))
    show("le compteur baisse de 1", a_qualifier(admin) == avant - 1, a_qualifier(admin))
    statut, rep = appel("DELETE", chemin, jeton=admin)
    show("effacer deux fois : 200 sans effet (idempotent), compteur inchange",
         statut == 200 and rep["suspicion_precedente"] == "ecartee" and rep["suspicion_securite"] == "ecartee" and a_qualifier(admin) == avant - 1, (statut, rep))
    statut, rep_rejeu = mail(outil, "zzsu-1", "phishing", titre=TITRE, extra={"demandeur_email": ADRESSE})
    show("un rejeu apres effacement ne la repose pas (l'informatique a tranche)",
         fiche(admin, t1["id"])["suspicion_securite"] == "ecartee" and a_qualifier(admin) == avant - 1, (statut, rep_rejeu))

    with Session(engine) as s:
        lignes = s.exec(select(AuditLog).where(AuditLog.action == "ticket_suspicion_effacee", AuditLog.target == t1["reference"])).all()
        details = " ".join(l.detail or "" for l in lignes)
    show("l'audit de l'effacement dit que la suspicion est devenue ecartee, sans donnee personnelle",
         "suspicion=phishing->ecartee" in details and "exemple" not in details and "confidentiel" not in details, details)

    print("== C7 Qualifier ou annuler ==")
    id_vol = rep_vol["id"]
    avant = a_qualifier(admin)
    statut, sec = appel("POST", f"/tickets/{id_vol}/securite/niveau", {"niveau_securite": "signale"}, admin)
    f = fiche(admin, id_vol)
    show("qualifier en \u00ab signale \u00bb : la suspicion est remplacee, le ticket compte toujours une fois",
         statut == 200 and f["niveau_securite"] == "signale" and f["suspicion_securite"] == "aucune" and a_qualifier(admin) == avant, (statut, f))
    appel("POST", f"/tickets/{id_vol}/securite/niveau", {"niveau_securite": "sans_suite"}, admin)
    show("classe sans suite : ne compte plus", a_qualifier(admin) == avant - 1, a_qualifier(admin))
    statut, rep_a = mail(outil, "zzsu-annule", "phishing")
    avant = a_qualifier(admin)
    appel("POST", f"/tickets/{rep_a['id']}/statut", {"statut": "annule"}, admin)
    show("un ticket suspect annule ne compte plus", a_qualifier(admin) == avant - 1, a_qualifier(admin))

    print("== C5 Campagne : le parent compte une fois ==")
    reglage_campagne(admin, 24, 1)  # seuil de 1 : le regroupement commence au deuxieme mail identique
    avant = a_qualifier_v1(compteur)
    objet = "ZZSU Votre colis est bloque cliquez ici"
    statut, parent = mail(outil, "zzsu-c1", "phishing", titre=objet, extra={"demandeur_email": ADRESSE})
    codes = [mail(outil, f"zzsu-c{i}", "phishing", titre=objet, extra={"demandeur_email": ADRESSE}) for i in range(2, 7)]
    show("six mails suspects identiques : un parent et cinq regroupes", statut == 200 and all(c[0] == 200 and c[1].get("regroupe") for c in codes), (statut, codes[:1]))
    show("la campagne compte une fois (+1, pas +6)", a_qualifier_v1(compteur) == avant + 1, a_qualifier_v1(compteur))
    show("le parent porte nb_mails = 6 et la suspicion", fiche(admin, parent["id"])["nb_mails"] == 6 and fiche(admin, parent["id"])["suspicion_securite"] == "phishing")

    avant = a_qualifier_v1(compteur)
    objet2 = "ZZSU Facture de decembre"
    statut, parent2 = mail(outil, "zzsu-d1", "aucune", titre=objet2, extra={"demandeur_email": ADRESSE})
    show("campagne dont le premier mail est anodin : ne compte pas", statut == 200 and a_qualifier_v1(compteur) == avant, (statut, parent2))
    statut, suite = mail(outil, "zzsu-d2", "phishing", titre=objet2, extra={"demandeur_email": ADRESSE})
    show("un mail suspect rejoint ce parent : il lui donne la suspicion (le signal ne se perd pas), compteur +1",
         statut == 200 and suite.get("regroupe") and fiche(admin, parent2["id"])["suspicion_securite"] == "phishing" and a_qualifier_v1(compteur) == avant + 1, (statut, suite))
    statut, suite = mail(outil, "zzsu-d3", "vol", titre=objet2, extra={"demandeur_email": ADRESSE})
    show("un autre mail suspect de la meme campagne : le parent garde sa suspicion, compteur inchange",
         fiche(admin, parent2["id"])["suspicion_securite"] == "phishing" and a_qualifier_v1(compteur) == avant + 1, (statut, suite))
    statut, rejeu = mail(outil, "zzsu-d2", "phishing", titre=objet2, extra={"demandeur_email": ADRESSE})
    show("rejeu d'un mail regroupe : inchange, compteur inchange", rejeu.get("resultat") == "inchange" and a_qualifier_v1(compteur) == avant + 1, (statut, rejeu))

    print("== C5 bis Seuil de regroupement par defaut (5) : sous le seuil, chaque mail suspect est un ticket ==")
    reglage_campagne(admin, 24, 5)
    avant = a_qualifier_v1(compteur)
    objet3 = "ZZSU Mettez a jour votre mot de passe maintenant"
    reponses = [mail(outil, f"zzsu-e{i}", "phishing", titre=objet3, extra={"demandeur_email": ADRESSE}) for i in range(1, 8)]
    show("sept mails suspects identiques : cinq tickets, deux mails regroupes",
         [r[1].get("resultat") for r in reponses].count("cree") == 5 and sum(1 for r in reponses if r[1].get("regroupe")) == 2, [r[1].get("resultat") for r in reponses])
    show("le chiffre monte de 5 (un par ticket sous le seuil), pas de 7 : limite connue et documentee", a_qualifier_v1(compteur) == avant + 5, a_qualifier_v1(compteur))
    reglage_campagne(admin, 0)

    print("== C10 Suspicion ecartee par l'informatique : elle tient pour toute la campagne (E1) ==")
    reglage_campagne(admin, 24, 1)
    objet4 = "ZZSU Alerte votre compte est suspendu"
    statut, parent4 = mail(outil, "zzsu-f1", "phishing", titre=objet4, extra={"demandeur_email": ADRESSE})
    avant = a_qualifier_v1(compteur)
    statut, rep = appel("DELETE", f"/tickets/{parent4['id']}/securite/suspicion", jeton=admin)
    show("l'informatique ecarte la suspicion du parent (faux positif) : etat \u00ab ecartee \u00bb, compteur -1",
         statut == 200 and rep["suspicion_securite"] == "ecartee" and a_qualifier_v1(compteur) == avant - 1, (statut, rep))
    def campagnes_v1():
        _, c = appel("GET", "/v1/tickets/compteurs", jeton=compteur)
        return c["securite_campagnes"], c["securite_campagnes_mails"]

    campagnes_avant = campagnes_v1()
    suites = [mail(outil, f"zzsu-f{i}", suspicion, titre=objet4, extra={"demandeur_email": ADRESSE})
              for i, suspicion in ((2, "phishing"), (3, "vol"), (4, "phishing"))]
    f4 = fiche(admin, parent4["id"])
    show("trois mails suspects suivants de la campagne : regroupes, comptes dans le parent",
         all(c[0] == 200 and c[1].get("regroupe") for c in suites) and f4["nb_mails"] == 4, (suites[0], f4["nb_mails"]))
    show("la suspicion ne revient pas : le parent reste \u00ab ecartee \u00bb", f4["suspicion_securite"] == "ecartee", f4["suspicion_securite"])
    show("le compteur reste exact (inchange), ni +1 ni +3", a_qualifier_v1(compteur) == avant - 1 and a_qualifier(admin) >= 0, a_qualifier_v1(compteur))
    show("securite_campagnes et securite_campagnes_mails ne comptent pas la campagne ecartee (4 mails, inchanges)",
         campagnes_v1() == campagnes_avant, (campagnes_avant, campagnes_v1()))
    show("ni alerte ni masquage : niveau \u00ab aucun \u00bb, aucun dossier de securite, titre lisible",
         f4["niveau_securite"] == "aucun" and appel("GET", f"/v1/tickets/{parent4['reference']}", jeton=outil)[1].get("titre") == objet4, f4["niveau_securite"])
    with Session(engine) as s:
        show("aucun dossier de securite cree par l'ecartement ni par les mails suivants", s.get(TicketSecurityDetail, parent4["id"]) is None)

    chemin = f"/tickets/{parent4['id']}/securite/suspicion"
    for nom, jeton, attendu in (("salarie (demandeur)", demandeur, 404), ("rh", jeton_rh, 403), ("lecture", jeton_lec, 403)):
        statut, _ = appel("DELETE", chemin, jeton=jeton)
        show(f"{nom} ne peut pas toucher a une suspicion ecartee : {attendu}", statut == attendu, statut)
    statut, _ = appel("DELETE", chemin, jeton=outil)
    show("jeton outil : DELETE refuse (401 ou 403)", statut in (401, 403), statut)
    statut, rep = mail(outil, "zzsu-f1", "ecartee", titre=objet4, extra={"demandeur_email": ADRESSE})
    show("le jeton outil ne peut pas poser \u00ab ecartee \u00bb : valeur hors liste fermee, 422", statut == 422, (statut, rep))
    for valeur in ("aucune", "phishing", "vol"):
        mail(outil, "zzsu-f1", valeur, titre=objet4, extra={"demandeur_email": ADRESSE})
    show("rejeux du parent avec aucune, phishing ou vol : la suspicion reste \u00ab ecartee \u00bb (le jeton ne la leve pas)",
         fiche(admin, parent4["id"])["suspicion_securite"] == "ecartee" and a_qualifier_v1(compteur) == avant - 1)
    show("les refus n'ont pas change l'etat ni le compteur", fiche(admin, parent4["id"])["suspicion_securite"] == "ecartee")

    statut, liste = appel("GET", "/tickets?suspicion_securite=ecartee&limit=200", jeton=admin)
    show("la liste de l'informatique filtre par suspicion = ecartee",
         statut == 200 and parent4["reference"] in {i["reference"] for i in liste["items"]} and all(i["suspicion_securite"] == "ecartee" for i in liste["items"]), statut)
    statut, liste = appel("POST", "/tickets/recherche", {"q": "ZZSU", "suspicion_securite": "ecartee", "limit": 200}, admin)
    show("la recherche accepte le meme filtre", statut == 200 and any(i["id"] == parent4["id"] for i in liste["items"]), statut)
    statut, liste = appel("GET", "/tickets?suspicion_securite=phishing&limit=200", jeton=admin)
    show("une suspicion ecartee n'apparait plus dans le filtre phishing", parent4["reference"] not in {i["reference"] for i in liste["items"]}, statut)
    statut, vue = appel("GET", f"/tickets/{parent4['id']}", jeton=demandeur)
    show("le salarie ne voit pas la suspicion ecartee (404 ou fiche sans champ de suspicion)",
         statut == 404 or (statut == 200 and "suspicion_securite" not in vue), (statut, vue))

    avant = a_qualifier_v1(compteur)
    campagnes_avant = campagnes_v1()
    statut, _ = appel("PUT", f"/tickets/{parent4['id']}", {"nature_code": "perte_vol_materiel"}, admin)
    f4 = fiche(admin, parent4["id"])
    show("passage en signale par la nature (modifier_ticket) : compte une fois (+1), la suspicion ecartee ne le compte pas en double",
         statut == 200 and f4["niveau_securite"] == "signale" and a_qualifier_v1(compteur) == avant + 1, (statut, f4["niveau_securite"]))
    show("la suspicion ecartee est remplacee par aucune au passage en signale, comme a la qualification", f4["suspicion_securite"] == "aucune", f4["suspicion_securite"])
    show("la campagne passee en signale compte une fois : securite_campagnes +1 et securite_campagnes_mails +4",
         campagnes_v1() == (campagnes_avant[0] + 1, campagnes_avant[1] + 4), (campagnes_avant, campagnes_v1()))
    statut, _ = appel("POST", f"/tickets/{parent4['id']}/securite/niveau", {"niveau_securite": "sans_suite"}, admin)
    show("classe sans suite : ne compte plus", statut == 200 and a_qualifier_v1(compteur) == avant, statut)

    reglage_campagne(admin, 0)
    statut, direct = mail(outil, "zzsu-g0", "phishing")
    appel("DELETE", f"/tickets/{direct['id']}/securite/suspicion", jeton=admin)
    avant = a_qualifier_v1(compteur)
    statut, _ = appel("POST", f"/tickets/{direct['id']}/securite/niveau", {"niveau_securite": "signale"}, admin)
    f = fiche(admin, direct["id"])
    show("passage direct aucun -> signale (POST /securite/niveau) sur un ticket ecartee : 200, compte une fois (+1), suspicion remplacee par aucune",
         statut == 200 and f["niveau_securite"] == "signale" and f["suspicion_securite"] == "aucune" and a_qualifier_v1(compteur) == avant + 1, (statut, f["niveau_securite"], f["suspicion_securite"]))
    appel("POST", f"/tickets/{direct['id']}/securite/niveau", {"niveau_securite": "sans_suite"}, admin)

    statut, simple = mail(outil, "zzsu-g1", "vol")
    avant = a_qualifier_v1(compteur)
    appel("DELETE", f"/tickets/{simple['id']}/securite/suspicion", jeton=admin)
    statut, _ = appel("POST", f"/tickets/{simple['id']}/statut", {"statut": "annule"}, admin)
    show("un ticket \u00ab ecartee \u00bb annule (changer_statut) : accepte, compteur inchange (il ne comptait deja plus)",
         statut == 200 and a_qualifier_v1(compteur) == avant - 1 and fiche(admin, simple["id"])["suspicion_securite"] == "ecartee", (statut, a_qualifier_v1(compteur), avant))

    print("== C8 Perimetre du compteur et liste ==")
    show("un jeton d'une autre entite ne voit aucun de ces tickets : compteur 0", a_qualifier_v1(compteur_autre) == 0, a_qualifier_v1(compteur_autre))
    statut, liste = appel("GET", "/tickets?suspicion_securite=phishing&limit=200", jeton=admin)
    refs = {i["reference"] for i in liste["items"]}
    show("la liste de l'informatique filtre par suspicion_securite", statut == 200 and parent["reference"] in refs and all(i["suspicion_securite"] == "phishing" for i in liste["items"]), (statut, len(refs)))
    statut, liste = appel("POST", "/tickets/recherche", {"q": "ZZSU", "suspicion_securite": "phishing", "limit": 200}, admin)
    show("la recherche accepte le meme filtre", statut == 200 and all(i["suspicion_securite"] == "phishing" for i in liste["items"]), (statut, liste))
    statut, _ = appel("GET", "/v1/tickets/compteurs", jeton=lecture_seule)
    show("un jeton sans le droit compteurs_tickets_lecture : 403 sur le compteur", statut == 403, statut)
    statut, _ = appel("GET", "/v1/tickets/compteurs")
    show("compteur /v1 sans jeton : 401", statut == 401, statut)

    print("== C11 Filtre Suspicion de la liste (active, phishing, vol, ecartee) ==")
    reglage_campagne(admin, 0)
    _, f_phi = mail(outil, "zzsu-f-phi", "phishing", titre="ZZSUFILTRE hameconnage haute", extra={"criticite": "haute"})
    _, f_vol = mail(outil, "zzsu-f-vol", "vol", titre="ZZSUFILTRE vol")
    _, f_eca = mail(outil, "zzsu-f-eca", "vol", titre="ZZSUFILTRE ecartee")
    appel("DELETE", f"/tickets/{f_eca['id']}/securite/suspicion", jeton=admin)
    _, f_aucune = mail(outil, "zzsu-f-aucune", None, titre="ZZSUFILTRE ordinaire")
    qualifies = set()
    for suffixe, niveaux in (("sig", ("signale",)), ("inc", ("signale", "incident")), ("ss", ("signale", "sans_suite"))):
        _, f_q = mail(outil, f"zzsu-f-q{suffixe}", "phishing", titre=f"ZZSUFILTRE qualifie {suffixe}")
        for niveau in niveaux:
            statut, _ = appel("POST", f"/tickets/{f_q['id']}/securite/niveau", {"niveau_securite": niveau}, admin)
            assert statut == 200, (niveau, statut)
        qualifies.add(f_q["reference"])

    def refs_filtre(corps=None, requete=""):
        """Statut, references des tickets ZZSUFILTRE rendus et total (POST /tickets/recherche si corps, sinon GET /tickets)."""
        if corps is not None:
            statut, liste = appel("POST", "/tickets/recherche", dict({"q": "ZZSUFILTRE", "limit": 200}, **corps), admin)
        else:
            statut, liste = appel("GET", f"/tickets?limit=200{requete}", jeton=admin)
        if statut != 200:
            return statut, None, None
        return statut, {i["reference"] for i in liste["items"] if "ZZSUFILTRE" in i["titre"]}, liste["total"]

    active = {f_phi["reference"], f_vol["reference"]}
    statut, refs, total = refs_filtre({"suspicion_securite": "active"})
    show("C1 POST recherche, suspicion = active : seuls hameconnage et vol, avec le total",
         statut == 200 and refs == active and total == 2, (statut, refs, total))
    statut, refs, _ = refs_filtre(requete="&suspicion_securite=active")
    show("C1 GET /tickets, suspicion = active : phishing et vol, ni ecartee, ni aucune, ni qualifie",
         statut == 200 and active <= refs and not ({f_eca["reference"], f_aucune["reference"]} | qualifies) & refs, (statut, refs))
    statut, liste = appel("GET", "/tickets?suspicion_securite=active&limit=200", jeton=admin)
    show("C1 GET /tickets, suspicion = active : chaque ticket rendu est phishing ou vol et le total les compte tous",
         statut == 200 and all(i["suspicion_securite"] in ("phishing", "vol") for i in liste["items"]) and liste["total"] == len(liste["items"]), (statut, liste))
    statut, refs, total = refs_filtre({"suspicion_securite": "ecartee"})
    show("C2 suspicion = ecartee : seul le ticket ecarte", statut == 200 and refs == {f_eca["reference"]} and total == 1, (statut, refs, total))
    statut, refs, _ = refs_filtre({"suspicion_securite": "phishing"})
    show("suspicion = phishing : seulement le hameconnage (filtre existant inchange)", statut == 200 and refs == {f_phi["reference"]}, (statut, refs))
    statut, refs, _ = refs_filtre({"suspicion_securite": "vol"})
    show("suspicion = vol : seulement le vol (l'ecarte n'en fait plus partie)", statut == 200 and refs == {f_vol["reference"]}, (statut, refs))
    statut, refs, total = refs_filtre({})
    show("C3 sans filtre de suspicion : les 7 tickets, liste d'aujourd'hui", statut == 200 and total == 7 and len(refs) == 7, (statut, total))
    statut, refs, _ = refs_filtre(requete="&suspicion_securite=")
    show("C3 parametre vide : ignore, comme sans parametre", statut == 200 and len(refs) == 7, (statut, refs))
    statut, refs, _ = refs_filtre({"suspicion_securite": "active", "statut": "nouveau", "criticite": "haute"})
    show("C4 active + statut Nouveau + criticite Haute : les filtres s'ajoutent (ET)", statut == 200 and refs == {f_phi["reference"]}, (statut, refs))
    statut, refs, total = refs_filtre({"suspicion_securite": "active", "statut": "resolu"})
    show("C5 active + statut sans ticket : liste vide, total 0", statut == 200 and refs == set() and total == 0, (statut, refs, total))
    # Incident et Sans suite ne s'obtiennent que par la qualification (tickets.py, changer_niveau_securite), qui remplace la suspicion :
    # quelle que soit la valeur du filtre, la combinaison est toujours vide (c'est ce que l'interface explique).
    for niveau in ("incident", "sans_suite"):
        for valeur in ("active", "phishing", "vol", "ecartee"):
            statut, refs, total = refs_filtre({"suspicion_securite": valeur, "niveau_securite": niveau})
            show(f"C6 suspicion {valeur} + securite {niveau} : toujours vide (qualifier remplace la suspicion)",
                 statut == 200 and refs == set() and total == 0, (statut, refs, total))
    statut, refs, total = refs_filtre({"suspicion_securite": "active", "niveau_securite": "signale"})
    show("C6 active + securite signale, tickets signales par la qualification : vide (C12 : un ticket signale par sa nature perd aussi sa suspicion)",
         statut == 200 and refs == set() and total == 0, (statut, refs, total))
    statut, refs, _ = refs_filtre({"suspicion_securite": "active", "niveau_securite": "aucun"})
    show("active + securite Ordinaires : les tickets suspects non qualifies", statut == 200 and refs == active, (statut, refs))

    for valeur in ("bidon", "Active", "aucune", "phishing,vol", "active ", "' OR 1=1 --"):
        statut, rep = appel("POST", "/tickets/recherche", {"q": "ZZSUFILTRE", "suspicion_securite": valeur}, admin)
        show(f"C7 POST recherche, valeur hors liste fermee {valeur!r} : 422 sans reprendre la valeur",
             statut == 422 and "bidon" not in json.dumps(rep) and "OR 1=1" not in json.dumps(rep), (statut, rep))
    for valeur in ("bidon", "Active", "aucune", "phishing,vol"):
        statut, rep = appel("GET", "/tickets?suspicion_securite=" + urllib.parse.quote(valeur), jeton=admin)
        show(f"C7 GET /tickets, valeur hors liste fermee {valeur!r} : 422", statut == 422, (statut, rep))
    statut, rep = appel("POST", "/tickets/recherche", {"q": "ZZSUFILTRE", "suspicion_securite": "x" * 41}, admin)
    show("C7 valeur trop longue : refusee (422)", statut == 422, statut)
    # Parametre repete : sans garde, la derniere valeur gagnerait et une valeur hors liste passerait en 200.
    for repete in ("bidon&suspicion_securite=active", "phishing&suspicion_securite=vol", "active&suspicion_securite=active",
                   "active&suspicion_securite=bidon", "&suspicion_securite=active"):
        statut, rep = appel("GET", "/tickets?suspicion_securite=" + repete, jeton=admin)
        show(f"C7 GET /tickets, parametre repete ?suspicion_securite={repete} : 422 pour l'informatique",
             statut == 422 and "bidon" not in json.dumps(rep), (statut, rep))
    # Une vraie liste JSON n'est pas une valeur : refusee, sans reprendre ce qui a ete envoye.
    for liste in (["active"], ["ZZREFLET"], ["phishing", "vol"]):
        statut, rep = appel("POST", "/tickets/recherche", {"q": "ZZSUFILTRE", "suspicion_securite": liste}, admin)
        show(f"C7 POST recherche, liste JSON {liste!r} : 422 sans reprendre la valeur",
             statut == 422 and "ZZREFLET" not in json.dumps(rep) and "phishing" not in json.dumps(rep), (statut, rep))

    statut, sans = appel("GET", "/tickets?limit=200", jeton=demandeur)
    show("point de depart salarie : sa liste existe et ne porte aucun champ de suspicion ni de niveau",
         statut == 200 and sans["items"] and all("suspicion_securite" not in i and "niveau_securite" not in i for i in sans["items"]), (statut, sans))
    for valeur in ("active", "phishing", "ecartee", "bidon", "Active", "x" * 100):
        statut, avec = appel("GET", "/tickets?limit=200&suspicion_securite=" + valeur, jeton=demandeur)
        show(f"C8 salarie, ?suspicion_securite={valeur[:12]} : parametre ignore, reponse identique a sans parametre, sans 422",
             statut == 200 and avec == sans, (statut, avec if statut != 200 else ""))
    for repete in ("bidon&suspicion_securite=active", "phishing&suspicion_securite=vol", "active&suspicion_securite=active"):
        statut, avec = appel("GET", "/tickets?limit=200&suspicion_securite=" + repete, jeton=demandeur)
        show(f"C8 salarie, parametre repete ?suspicion_securite={repete} : ignore, reponse identique a sans parametre, sans 422",
             statut == 200 and avec == sans, (statut, avec if statut != 200 else ""))
    statut, _ = appel("POST", "/tickets/recherche", {"q": "", "suspicion_securite": "active"}, demandeur)
    show("C9 salarie : POST /tickets/recherche refuse (404), valeur valide", statut == 404, statut)
    statut, _ = appel("POST", "/tickets/recherche", {"q": "", "suspicion_securite": "bidon"}, demandeur)
    show("C9 salarie : POST /tickets/recherche refuse (404), valeur invalide : pas de 422 qui renseignerait", statut == 404, statut)
    statut, _ = appel("POST", "/tickets/recherche", {"suspicion_securite": "active"})
    show("POST /tickets/recherche sans jeton : 401", statut == 401, statut)
    for nom, jeton in (("rh", jeton_rh), ("lecture", jeton_lec)):
        statut, _ = appel("GET", "/tickets?suspicion_securite=active", jeton=jeton)
        show(f"role {nom} : GET /tickets refuse (403 ou 404), filtre ou non", statut in (403, 404), statut)
        statut, _ = appel("POST", "/tickets/recherche", {"suspicion_securite": "active"}, jeton)
        show(f"role {nom} : POST /tickets/recherche refuse (403 ou 404)", statut in (403, 404), statut)

    print("== C12 Passage en signale par une modification : la suspicion est effacee, la trace reste dans l'audit ==")
    nature_secu = "perte_vol_materiel"  # nature de la migration 0025 dont signale_securite est vrai
    statut, rep_s = mail(outil, "zzsu-s1", "phishing", titre="ZZSU signale par nature", extra={"demandeur_email": ADRESSE})
    avant = a_qualifier(admin)
    statut, _ = appel("PUT", f"/tickets/{rep_s['id']}", {"nature_code": nature_secu}, admin)
    f = fiche(admin, rep_s["id"])
    show("GIVEN une suspicion phishing WHEN l'informatique passe le ticket en signale (nature de securite) THEN suspicion = aucune",
         statut == 200 and f["niveau_securite"] == "signale" and f["suspicion_securite"] == "aucune", (statut, f["niveau_securite"], f["suspicion_securite"]))
    show("le ticket compte toujours une fois dans \u00ab Securite a qualifier \u00bb (signale, plus de double compte)", a_qualifier(admin) == avant, a_qualifier(admin))
    with Session(engine) as s:
        lignes = s.exec(select(AuditLog).where(AuditLog.action == "ticket_suspicion_effacee", AuditLog.target == rep_s["reference"])).all()
        details = " ".join(l.detail or "" for l in lignes)
    show("l'audit garde la valeur precedente (suspicion=phishing->aucune), sans donnee personnelle",
         "suspicion=phishing->aucune" in details and "exemple" not in details and "confidentiel" not in details and "signale par nature" not in details, details)
    statut, liste = appel("GET", "/tickets?suspicion_securite=active&niveau_securite=signale&limit=200", jeton=admin)
    show("le filtre Suspicion active ne retrouve plus ce ticket signale", statut == 200 and rep_s["reference"] not in {i["reference"] for i in liste["items"]}, statut)

    statut, rep_b = mail(outil, "zzsu-s2", "vol")
    statut, _ = appel("PUT", f"/tickets/{rep_b['id']}", {"criticite": "haute"}, admin)
    f = fiche(admin, rep_b["id"])
    show("GIVEN une suspicion WHEN la modification ne touche pas au niveau de securite (criticite) THEN la suspicion est inchangee",
         statut == 200 and f["niveau_securite"] == "aucun" and f["suspicion_securite"] == "vol" and f["criticite"] == "haute", (statut, f["niveau_securite"], f["suspicion_securite"]))
    statut, _ = appel("PUT", f"/tickets/{rep_b['id']}", {"nature_code": "autre"}, admin)
    show("une nature sans securite ne touche pas non plus a la suspicion", statut == 200 and fiche(admin, rep_b["id"])["suspicion_securite"] == "vol", statut)

    statut, rep_d = mail(outil, "zzsu-s3", "phishing", extra={"demandeur_email": ADRESSE})
    chemin_d = f"/tickets/{rep_d['id']}"
    for nom, jeton, attendu in (("salarie (demandeur), comportement conserve", demandeur, 403), ("rh", jeton_rh, 403), ("lecture", jeton_lec, 403)):
        statut, _ = appel("PUT", chemin_d, {"nature_code": nature_secu}, jeton)
        show(f"GIVEN {nom} WHEN il tente de passer le ticket en signale THEN refus {attendu}", statut == attendu, statut)
    statut, _ = appel("PUT", "/tickets/999999999", {"nature_code": nature_secu}, demandeur)
    show("la reponse refusee au salarie est la meme pour un ticket inexistant (rien ne revele l'existence)", statut == 403, statut)
    statut, _ = appel("PUT", chemin_d, {"nature_code": nature_secu})
    show("sans authentification : 401", statut == 401, statut)
    f = fiche(admin, rep_d["id"])
    show("apres ces refus : ni niveau ni suspicion n'ont bouge", f["niveau_securite"] == "aucun" and f["suspicion_securite"] == "phishing", f)

    statut, rep_v = mail(outil, "zzsu-s4", "phishing", extra={"demandeur_email": ADRESSE})
    statut, rep = mail(outil, "zzsu-s4", "phishing", extra={"demandeur_email": ADRESSE, "nature_code": nature_secu})
    f = fiche(admin, rep_v["id"])
    show("PUT /v1 (jeton outil) qui change la nature en securite : meme regle, suspicion = aucune",
         statut == 200 and rep["resultat"] == "modifie" and f["niveau_securite"] == "signale" and f["suspicion_securite"] == "aucune", (statut, rep, f["suspicion_securite"]))
    attendre_file_vide()
    with Session(engine) as s:
        lignes = s.exec(select(AuditLog).where(AuditLog.action == "ticket_suspicion_effacee", AuditLog.target == rep_v["reference"])).all()
        details = " ".join(l.detail or "" for l in lignes)
    show("la voie /v1 trace aussi la valeur precedente", "suspicion=phishing->aucune" in details, details)

    print("== C13 Qualification : l'ancienne suspicion reste dans l'audit ==")
    statut, rep_q = mail(outil, "zzsu-q1", "phishing", titre="ZZSU qualifie avec suspicion")
    statut, _ = appel("POST", f"/tickets/{rep_q['id']}/securite/niveau", {"niveau_securite": "signale"}, admin)
    f = fiche(admin, rep_q["id"])
    show("GIVEN une suspicion phishing WHEN l'informatique qualifie le ticket THEN suspicion = aucune",
         statut == 200 and f["suspicion_securite"] == "aucune" and f["niveau_securite"] == "signale", (statut, f["suspicion_securite"]))
    details = traces_suspicion(rep_q["reference"])
    show("l'audit garde la valeur precedente, une seule fois, sans donnee personnelle",
         details == ["suspicion=phishing->aucune"], details)
    statut, _ = appel("POST", f"/tickets/{rep_q['id']}/securite/niveau", {"niveau_securite": "incident"}, admin)
    show("une deuxieme qualification (signale vers incident) n'ajoute aucune trace de suspicion", traces_suspicion(rep_q["reference"]) == details, traces_suspicion(rep_q["reference"]))
    statut, rep_n = mail(outil, "zzsu-q2", "aucune")
    appel("POST", f"/tickets/{rep_n['id']}/securite/niveau", {"niveau_securite": "signale"}, admin)
    show("GIVEN aucune suspicion WHEN le ticket est qualifie THEN pas de trace de suspicion", traces_suspicion(rep_n["reference"]) == [], traces_suspicion(rep_n["reference"]))
    statut, rep_r = mail(outil, "zzsu-q3", "vol")
    chemin_q = f"/tickets/{rep_r['id']}/securite/niveau"
    for nom, jeton, attendu in (("salarie (demandeur)", demandeur, (403, 404)), ("rh", jeton_rh, (403,)), ("lecture", jeton_lec, (403,)), ("sans jeton", None, (401,))):
        statut, _ = appel("POST", chemin_q, {"niveau_securite": "signale"}, jeton)
        show(f"GIVEN {nom} WHEN il tente de qualifier THEN refus {attendu}", statut in attendu, statut)
    f = fiche(admin, rep_r["id"])
    show("apres ces refus : suspicion intacte, aucune trace", f["suspicion_securite"] == "vol" and traces_suspicion(rep_r["reference"]) == [], f)
    statut, _ = appel("POST", chemin_q, {"niveau_securite": "aucun"}, admin)
    show("qualification refusee par l'etat (retour a aucun : 409) : suspicion intacte, aucune trace",
         statut == 409 and fiche(admin, rep_r["id"])["suspicion_securite"] == "vol" and traces_suspicion(rep_r["reference"]) == [], statut)

    print("== C14 Migration 0044 : rattrapage des tickets qualifies et suspects ==")
    cas = {}
    for cle, suspicion in (("a", "phishing"), ("b", "vol"), ("c", "phishing"), ("d", "phishing"), ("e", "phishing"), ("f", "aucune")):
        statut, rep_m = mail(outil, f"zzsu-m{cle}", suspicion)
        assert statut == 200, rep_m
        cas[cle] = rep_m
    appel("DELETE", f"/tickets/{cas['e']['id']}/securite/suspicion", jeton=admin)  # ecartee : decision de l'informatique, a laisser
    with Session(engine) as sess:  # etat que l'ancien code pouvait laisser : qualifie ET suspect (ecrit en base, hors du code actuel)
        for cle, niveau in (("a", "signale"), ("b", "incident"), ("c", "sans_suite"), ("e", "signale"), ("f", "signale")):
            sess.exec(update(Ticket).where(Ticket.id == cas[cle]["id"]).values(niveau_securite=niveau))
        sess.commit()
    avant = {cle: fiche(admin, rep_m["id"]) for cle, rep_m in cas.items()}
    show("point de depart : les trois tickets qualifies portent une suspicion active, le quatrieme attend, le cinquieme est ecarte",
         [avant[c]["suspicion_securite"] for c in "abcdef"] == ["phishing", "vol", "phishing", "phishing", "ecartee", "aucune"],
         [avant[c]["suspicion_securite"] for c in "abcdef"])
    with Session(engine) as sess:
        rapport_avant = audit_chaine.verifier_chaine(sess)
        # 0047.downgrade desactive volontairement correctif_securite et 0047.upgrade ne la reactive pas :
        # on memorise son etat pour le restaurer apres le cycle downgrade/upgrade sur la base partagee.
        nat_cor_avant = sess.execute(text(
            "SELECT actif, suivi_correctif FROM ticket_natures WHERE code = 'correctif_securite'"
        )).first()
    cfg = Config("/app/alembic.ini")
    try:
        command.downgrade(cfg, "0043")
        with Session(engine) as sess:
            version = sess.execute(text("SELECT version_num FROM alembic_version")).scalar()
            lignes = sess.exec(select(AuditLog).where(AuditLog.action == "ticket_suspicion_effacee", AuditLog.target.in_([cas[c]["reference"] for c in "abcdf"]))).all()
        show("retour arriere a 0043 : sans effet sur les donnees ni sur l'audit (rien supprime)", version == "0043" and len(lignes) == 0, (version, len(lignes)))
        command.upgrade(cfg, "head")
        apres = {cle: fiche(admin, rep_m["id"]) for cle, rep_m in cas.items()}
        show("GIVEN un ticket qualifie avec suspicion WHEN la migration passe THEN suspicion = aucune (signale, incident, sans suite)",
             [apres[c]["suspicion_securite"] for c in "abc"] == ["aucune"] * 3, [apres[c]["suspicion_securite"] for c in "abc"])
        show("GIVEN un ticket non qualifie, ecarte ou sans suspicion THEN la migration n'y touche pas",
             [apres[c]["suspicion_securite"] for c in "def"] == ["phishing", "ecartee", "aucune"], [apres[c]["suspicion_securite"] for c in "def"])
        show("ni le niveau ni la date de mise a jour des tickets ne bougent",
             all(apres[c]["niveau_securite"] == avant[c]["niveau_securite"] and apres[c]["maj_le"] == avant[c]["maj_le"] for c in cas), "")
        attendu = {"a": "suspicion=phishing->aucune", "b": "suspicion=vol->aucune", "c": "suspicion=phishing->aucune"}
        with Session(engine) as sess:
            traces = {c: sess.exec(select(AuditLog).where(AuditLog.action == "ticket_suspicion_effacee", AuditLog.target == cas[c]["reference"])).all() for c in cas}
        show("une entree d'audit par ticket rattrape, acteur systeme, ancienne valeur dans le detail",
             all(len(traces[c]) == 1 and traces[c][0].actor == "systeme" and traces[c][0].detail == attendu[c] for c in "abc"), {c: len(traces[c]) for c in cas})
        show("aucune trace d'effacement vers aucune pour les tickets laisses tels quels (l'ecartement de e garde sa propre trace)",
             all(l.detail != "suspicion=phishing->aucune" for c in "def" for l in traces[c]) and traces["d"] == [] and traces["f"] == []
             and [l.detail for l in traces["e"]] == ["suspicion=phishing->ecartee"], {c: [l.detail for l in traces[c]] for c in "def"})
        show("les entrees sont sans adresse ni objet", all("exemple" not in (traces[c][0].detail or "") and traces[c][0].ip is None for c in "abc"), "")
        with Session(engine) as sess:
            rapport_apres = audit_chaine.verifier_chaine(sess)
            chaine_ok = True
            for c in "abc":  # la base de test partagee peut deja porter une rupture d'une autre suite : on controle donc les lignes ajoutees elles-memes
                r = traces[c][0]
                attendu_hmac = audit_chaine.calculer_empreinte(chaine_seq=r.chaine_seq, chaine_precedent=r.chaine_precedent, ts=r.ts, actor=r.actor,
                                                               action=r.action, target=r.target, status=r.status, ip=r.ip, detail=r.detail, confirme_par=r.confirme_par)
                precedente = sess.exec(select(AuditLog).where(AuditLog.chaine_seq == r.chaine_seq - 1)).first()
                chaine_ok = chaine_ok and r.chaine_empreinte == attendu_hmac and precedente is not None and r.chaine_precedent == precedente.chaine_empreinte
        show("les trois entrees sont chainees : empreinte HMAC recalculee identique, suite contigue a la ligne precedente", chaine_ok, "")
        show("la verification de la chaine ne trouve aucune rupture nouvelle (valide si elle l'etait avant)",
             rapport_apres["premiere_rupture_id"] == rapport_avant["premiere_rupture_id"] and (rapport_avant["statut"] != "ok" or rapport_apres["statut"] == "ok"),
             (rapport_avant["premiere_rupture_id"], rapport_apres["premiere_rupture_id"], rapport_apres["statut"]))
        command.downgrade(cfg, "0043")
        command.upgrade(cfg, "head")
        with Session(engine) as sess:
            retraces = sess.exec(select(AuditLog).where(AuditLog.action == "ticket_suspicion_effacee", AuditLog.target.in_([cas[c]["reference"] for c in "abc"]))).all()
        show("rejouer la migration ne trace rien de plus (idempotente)", len(retraces) == 3, len(retraces))
    finally:
        command.upgrade(cfg, "head")
        if nat_cor_avant is not None:
            with Session(engine) as sess:
                sess.execute(text(
                    "UPDATE ticket_natures SET actif = :a, suivi_correctif = :sc WHERE code = 'correctif_securite'"
                ), {"a": bool(nat_cor_avant[0]), "sc": bool(nat_cor_avant[1])})
                sess.commit()

    print("== C15 Suspicion annoncee a la creation d'un ticket deja qualifie : une trace dans ticket_creation ==")
    ecriture_autre = creer_jeton(admin, "ZZSU ecriture autre entite", "zzsu_e", droits, ent2["id"])
    with Session(engine) as sess:
        rapport_15 = audit_chaine.verifier_chaine(sess)

    def creations(reference):
        attendre_file_vide()
        with Session(engine) as sess:
            return [l.detail or "" for l in sess.exec(select(AuditLog).where(AuditLog.action == "ticket_creation", AuditLog.target == reference)).all()]

    def annoncees():
        with Session(engine) as sess:
            return sess.exec(select(AuditLog).where(AuditLog.action == "ticket_creation", AuditLog.detail.contains("suspicion_annoncee"))).all()

    statut, rep = mail(outil, "zzsu-15a", "phishing")
    show("non qualifiee : detail inchange (suspicion=phishing, pas de suspicion_annoncee)",
         statut == 200 and creations(rep["reference"]) == [f"canal=email nature=autre suspicion=phishing jeton={outil_id}"], (statut, creations(rep["reference"])))
    statut, rep = mail(outil, "zzsu-15b", "phishing", extra={"signaler_securite": True})
    t = fiche(admin, rep["id"])
    show("qualifiee + phishing : signale, suspicion vide en lecture", t["niveau_securite"] == "signale" and t["suspicion_securite"] == "aucune", t)
    show("une seule entree ticket_creation, suspicion_annoncee=phishing, jamais suspicion=",
         creations(rep["reference"]) == [f"canal=email nature=autre suspicion_annoncee=phishing jeton={outil_id}"], creations(rep["reference"]))
    statut, rep = mail(outil, "zzsu-15c", "vol", extra={"signaler_securite": True})
    show("qualifiee + vol : suspicion_annoncee=vol", creations(rep["reference"]) == [f"canal=email nature=autre suspicion_annoncee=vol jeton={outil_id}"], creations(rep["reference"]))
    statut, rep = mail(outil, "zzsu-15d", "aucune", extra={"signaler_securite": True})
    show("qualifiee + aucune : aucune mention de suspicion", creations(rep["reference"]) == [f"canal=email nature=autre jeton={outil_id}"], creations(rep["reference"]))
    statut, rep = mail(outil, "zzsu-15e", None, extra={"signaler_securite": True})
    show("qualifiee, champ absent : aucune mention de suspicion", creations(rep["reference"]) == [f"canal=email nature=autre jeton={outil_id}"], creations(rep["reference"]))

    avant = len(annoncees())
    corps_refuse = {"suspicion": "phishing", "extra": {"signaler_securite": True}}
    statut, _ = mail(lecture_seule, "zzsu-15f", **corps_refuse)
    show("jeton sans tickets_ecriture : 403, aucune trace", statut == 403 and len(annoncees()) == avant, statut)
    statut, _ = mail(ecriture_autre, "zzsu-15g", "phishing", extra={"signaler_securite": True, "demandeur_email": ADRESSE})
    show("jeton hors perimetre : refus (403 ou 404), aucune trace", statut in (403, 404) and len(annoncees()) == avant, statut)
    statut, _ = mail(None, "zzsu-15h", **corps_refuse)
    show("sans jeton : 401, aucune trace", statut == 401 and len(annoncees()) == avant, statut)
    statut, rep = mail(outil, "zzsu-15i", "phishing", dry_run=True, extra={"signaler_securite": True})
    show("simulation : aucun ticket, aucune entree", statut == 200 and rep["simulation"] is True and len(annoncees()) == avant, (statut, rep))
    statut, _ = mail(outil, "zzsu-15j", "phishing", canal="api", extra={"signaler_securite": True})
    show("canal api + suspicion : 422, aucune trace", statut == 422 and len(annoncees()) == avant, statut)
    with Session(engine) as sess:
        rapport_fin = audit_chaine.verifier_chaine(sess)
    show("la chaine d'audit n'a aucune rupture nouvelle",
         rapport_fin["premiere_rupture_id"] == rapport_15["premiere_rupture_id"] and (rapport_15["statut"] != "ok" or rapport_fin["statut"] == "ok"),
         (rapport_15["premiere_rupture_id"], rapport_fin["premiere_rupture_id"], rapport_fin["statut"]))
    show("details exportes : codes et categorie seulement", all("exemple" not in l.detail and "@" not in l.detail for l in annoncees()), [l.detail for l in annoncees()])

    print("== C9 Audit sans donnee personnelle ==")
    with Session(engine) as s:
        lignes = s.exec(select(AuditLog).where(AuditLog.action == "ticket_creation", AuditLog.target == t1["reference"])).all()
        details = " ".join(l.detail or "" for l in lignes)
    show("l'audit de creation porte la suspicion", "suspicion=phishing" in details, details)
    show("ni adresse, ni objet de mail dans l'audit", "exemple" not in details and "confidentiel" not in details, details)


if __name__ == "__main__":
    main()
