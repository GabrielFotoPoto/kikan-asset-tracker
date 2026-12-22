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

"""Controle HTTP de l'hebergement des jetons d'API (local ou externe) et des adresses autorisees, sur la pile de test isolee.

Le script joint l'API directement (http://localhost:8000 dans le conteneur) : l'adresse vue par Kikan est 127.0.0.1, un pair
qui n'est pas un proxy de confiance, donc tout X-Real-IP ou X-Forwarded-For envoye ici est ignore. Le passage par le nginx
de Kikan (qui ecrase X-Real-IP) n'est pas rejoue : il est couvert par les tests de auth.client_ip.

Jeton local accepte depuis la bonne adresse et refuse ailleurs (401 neutre, trace), en-tetes falsifies sans effet, jeton
externe sans liste inchange, jeton externe avec liste, migration des jetons existants (descente puis remontee), ecran
(creation, restriction permise, elargissement refuse, roles), aucune route /v1 pour changer l'hebergement. Donnees fictives.
"""
import json
import os
import secrets
import sys
import urllib.error
import urllib.request

from alembic import command
from alembic.config import Config
from sqlalchemy import delete, func, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.db import engine
from app.models import Account, AccountScope, ApiToken, ApiTokenScope, AuditLog, Entite

BASE = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
MARQUEUR = "ZZHB" + secrets.token_hex(3).upper()
SECRET_TEST = secrets.token_urlsafe(24)
ICI = "127.0.0.1/32"
AILLEURS = "10.200.0.12/32"
echecs = 0


def verifier(libelle, condition):
    global echecs
    echecs += not condition
    print(("PASS " if condition else "FAIL ") + libelle)


def appel(methode, chemin, corps=None, *, cookie=None, jeton=None, entetes=None):
    headers = {"Content-Type": "application/json", **(entetes or {})}
    if cookie:
        headers.update({"Cookie": "kikan_session=" + cookie, "X-Kikan-Request": "1"})
    if jeton:
        headers["Authorization"] = "Bearer " + jeton
    data = json.dumps(corps).encode() if corps is not None else None
    requete = urllib.request.Request(BASE + chemin, data=data, method=methode, headers=headers)
    try:
        reponse = urllib.request.urlopen(requete, timeout=60)
    except urllib.error.HTTPError as erreur:
        reponse = erreur
    with reponse:
        contenu = reponse.read()
        if reponse.headers.get_content_type() == "application/json":
            contenu = json.loads(contenu)
        return reponse.status, contenu


def connexion(nom, mot_de_passe):
    statut, corps = appel("POST", "/auth/login", {"username": nom, "password": mot_de_passe})
    assert statut == 200, f"Connexion de test refusee ({statut})"
    return corps["access_token"]


def creer(admin, nom, *, hebergement=None, ips=None):
    corps = {"nom": MARQUEUR + " " + nom, "droits": ["assets_lecture"], "portee_globale": True, "jours": 1}
    if hebergement is not None:
        corps["hebergement"] = hebergement
    if ips is not None:
        corps["ips_autorisees"] = ips
    return appel("POST", "/integrations/tokens", corps, cookie=admin)


def dernier_audit():
    with Session(engine) as session:
        return session.exec(select(func.coalesce(func.max(AuditLog.id), 0))).one()


def traces(debut, action):
    with Session(engine) as session:
        return session.exec(select(AuditLog).where(AuditLog.id > debut, AuditLog.action == action)).all()


def jeton_en_base(token_id):
    with Session(engine) as session:
        return session.get(ApiToken, token_id)


def nettoyage():
    with Session(engine) as session:
        tokens = select(ApiToken.id).where(ApiToken.nom.startswith(MARQUEUR))
        comptes = select(Account.id).where(Account.username.startswith("test_" + MARQUEUR.lower()))
        for requete in (delete(ApiTokenScope).where(ApiTokenScope.token_id.in_(tokens)),
                        delete(ApiToken).where(ApiToken.id.in_(tokens)),
                        delete(AccountScope).where(AccountScope.account_id.in_(comptes)),
                        delete(Account).where(Account.id.in_(comptes))):
            session.execute(requete)
        session.commit()


def verifier_creation(admin):
    statut, defaut = creer(admin, "defaut")
    verifier("creation sans hebergement : externe, sans liste (defaut protecteur)", statut == 201
             and defaut["hebergement"] == "externe" and defaut["ips_autorisees"] == [])
    statut, _ = creer(admin, "local sans ip", hebergement="local")
    verifier("jeton local sans adresse refuse (422)", statut == 422)
    for mauvais, libelle in ((["10.0.0.0/8"], "reseau trop large"), (["abc"], "adresse invalide"),
                             (["0.0.0.0/0"], "toute adresse")):
        statut, reponse = creer(admin, "mauvais", hebergement="local", ips=mauvais)
        verifier(f"creation refusee ({libelle}) : 422 sans renvoyer la valeur", statut == 422
                 and mauvais[0] not in json.dumps(reponse))
    statut, local = creer(admin, "local", hebergement="local", ips=[" 127.0.0.1 ", "fd00::12"])
    verifier("jeton local cree, adresses normalisees", statut == 201 and local["hebergement"] == "local"
             and local["ips_autorisees"] == [ICI, "fd00::12/128"])
    return defaut, local


def verifier_acces(admin, defaut, local):
    statut, _ = appel("GET", "/v1/me", jeton=local["jeton"])
    verifier("jeton local accepte depuis une adresse de sa liste", statut == 200)
    statut, _ = appel("GET", "/v1/me", jeton=defaut["jeton"])
    verifier("jeton externe sans liste : comportement inchange", statut == 200)

    _, ailleurs = creer(admin, "ailleurs", hebergement="local", ips=[AILLEURS])
    debut = dernier_audit()
    statut, refus = appel("GET", "/v1/me", jeton=ailleurs["jeton"])
    statut_faux, faux = appel("GET", "/v1/me", jeton="kik_" + secrets.token_urlsafe(32))
    verifier("jeton local hors liste : 401 neutre, identique a un jeton invalide", statut == 401 and statut_faux == 401
             and refus == faux)
    trace = traces(debut, "jeton_api_adresse_refusee")
    verifier("refus trace (jeton, adresse, 401), sans le secret", len(trace) == 1
             and trace[0].target == str(ailleurs["id"]) and trace[0].ip == "127.0.0.1" and trace[0].status == 401
             and ailleurs["jeton"] not in (trace[0].detail or ""))
    verifier("refus avant tout usage : compteur d'utilisation inchange", jeton_en_base(ailleurs["id"]).utilisations == 0)
    for entetes in ({"X-Real-IP": "10.200.0.12"}, {"X-Forwarded-For": "10.200.0.12"},
                    {"X-Forwarded-For": "10.200.0.12", "X-Real-IP": "10.200.0.12", "Forwarded": "for=10.200.0.12"}):
        statut, _ = appel("GET", "/v1/me", jeton=ailleurs["jeton"], entetes=entetes)
        verifier(f"en-tetes falsifies hors proxy de confiance ignores ({', '.join(entetes)}) : 401", statut == 401)
    statut, _ = appel("GET", "/v1/me", jeton=local["jeton"], entetes={"X-Real-IP": "10.200.0.12"})
    verifier("un X-Real-IP falsifie ne fait pas sortir non plus de la liste (adresse reelle gardee)", statut == 200)

    _, externe_liste = creer(admin, "externe liste", hebergement="externe", ips=[AILLEURS])
    statut, _ = appel("GET", "/v1/me", jeton=externe_liste["jeton"])
    _, externe_ici = creer(admin, "externe ici", hebergement="externe", ips=[ICI])
    statut_ici, _ = appel("GET", "/v1/me", jeton=externe_ici["jeton"])
    verifier("jeton externe avec liste : refuse hors liste, accepte dans la liste", statut == 401 and statut_ici == 200)
    return ailleurs


def verifier_v1(admin, local):
    """GET /v1/jetons : hebergement et "restreint par IP", jamais la liste des adresses (minimisation)."""
    statut, lecteur = appel("POST", "/integrations/tokens", {"nom": MARQUEUR + " lecteur", "droits": ["jetons_lecture"],
                                                            "portee_globale": True, "jours": 1}, cookie=admin)
    statut, jetons = appel("GET", "/v1/jetons", jeton=lecteur["jeton"]) if statut == 201 else (statut, [])
    vu = next((j for j in jetons if j["id"] == local["id"]), {}) if statut == 200 else {}
    vu_lecteur = next((j for j in jetons if j["id"] == lecteur["id"]), {}) if statut == 200 else {}
    texte = json.dumps(jetons)
    verifier("GET /v1/jetons : hebergement et restreint_par_ip, sans la liste d'adresses", statut == 200
             and vu.get("hebergement") == "local" and vu.get("restreint_par_ip") is True
             and vu_lecteur.get("hebergement") == "externe" and vu_lecteur.get("restreint_par_ip") is False
             and "ips_autorisees" not in texte and "127.0.0.1" not in texte and "fd00" not in texte
             and AILLEURS.split("/")[0] not in texte)


def verifier_ecran(admin, cookie_rh, defaut, local):
    debut = dernier_audit()
    statut, vue = appel("PUT", f"/integrations/tokens/{defaut['id']}/hebergement",
                        {"hebergement": "local", "ips_autorisees": ["127.0.0.1", "fd00::/64"]}, cookie=admin)
    verifier("restriction externe -> local avec adresses : permise", statut == 200 and vue["hebergement"] == "local")
    trace = traces(debut, "jeton_api_reseau_restreint")
    verifier("restriction tracee (avant -> apres)", len(trace) == 1 and "externe -> local" in trace[0].detail)
    statut, vue = appel("PUT", f"/integrations/tokens/{defaut['id']}/hebergement",
                        {"hebergement": "local", "ips_autorisees": ["127.0.0.1", "fd00::12"]}, cookie=admin)
    verifier("restriction d'un reseau a une adresse incluse : permise", statut == 200
             and vue["ips_autorisees"] == [ICI, "fd00::12/128"])
    for corps, libelle in (({"hebergement": "externe", "ips_autorisees": ["127.0.0.1"]}, "repasser en externe"),
                           ({"hebergement": "local", "ips_autorisees": ["127.0.0.1", "10.200.0.12"]}, "ajouter une adresse"),
                           ({"hebergement": "local", "ips_autorisees": ["127.0.0.0/24"]}, "elargir un reseau"),
                           ({"hebergement": "local", "ips_autorisees": []}, "vider la liste")):
        statut, reponse = appel("PUT", f"/integrations/tokens/{defaut['id']}/hebergement", corps, cookie=admin)
        verifier(f"elargissement refuse ({libelle}) : 422", statut == 422)
    verifier("apres les refus : hebergement et adresses inchanges", jeton_en_base(defaut["id"]).hebergement == "local"
             and jeton_en_base(defaut["id"]).ips_autorisees == f"{ICI},fd00::12/128")
    statut, _ = appel("PUT", f"/integrations/tokens/{local['id']}/hebergement",
                      {"hebergement": "local", "ips_autorisees": ["127.0.0.1"], "droits": ["users_ecriture"]}, cookie=admin)
    verifier("champ etranger refuse (422)", statut == 422)
    statut, _ = appel("PUT", f"/integrations/tokens/{local['id']}/hebergement",
                      {"hebergement": "local", "ips_autorisees": ["127.0.0.1"]}, cookie=cookie_rh)
    verifier("compte rh : 403", statut == 403)
    statut, _ = appel("PUT", f"/integrations/tokens/{local['id']}/hebergement",
                      {"hebergement": "local", "ips_autorisees": ["127.0.0.1"]}, jeton=local["jeton"])
    verifier("un jeton d'API ne change jamais un hebergement (401)", statut == 401)
    statut, _ = appel("PUT", f"/integrations/tokens/{2_147_483_647}/hebergement",
                      {"hebergement": "local", "ips_autorisees": ["127.0.0.1"]}, cookie=admin)
    verifier("jeton inconnu : 404", statut == 404)
    appel("POST", f"/integrations/tokens/{local['id']}/revoquer", {}, cookie=admin)
    statut, _ = appel("PUT", f"/integrations/tokens/{local['id']}/hebergement",
                      {"hebergement": "local", "ips_autorisees": ["127.0.0.1"]}, cookie=admin)
    verifier("jeton revoque : 409", statut == 409)
    for methode, chemin in (("PUT", "/v1/jetons/1/hebergement"), ("PATCH", "/v1/jetons/1"), ("PUT", "/v1/jetons/1/ips"),
                            ("POST", "/v1/jetons/1/hebergement")):
        statut, _ = appel(methode, chemin, {"hebergement": "externe"}, jeton=defaut["jeton"])
        verifier(f"aucune route /v1 pour l'hebergement : {methode} {chemin} -> {statut}", statut in (403, 404, 405))


def verifier_base(admin):
    with Session(engine) as session:
        try:
            session.add(ApiToken(nom=MARQUEUR + " brut", token_hash=secrets.token_hex(32), prefixe="kik_test", source="api",
                                 droits="assets_lecture", expire_le=__import__("datetime").date.today(),
                                 hebergement="local", ips_autorisees=None))
            session.commit()
            refuse = False
        except IntegrityError:
            session.rollback()
            refuse = True
    verifier("contrainte de base : un jeton local sans adresse est refuse", refuse)
    with Session(engine) as session:
        try:
            session.execute(text("UPDATE api_tokens SET hebergement = 'autre' WHERE nom LIKE :m"), {"m": MARQUEUR + "%"})
            session.commit()
            refuse = False
        except IntegrityError:
            session.rollback()
            refuse = True
    verifier("contrainte de base : hebergement inconnu refuse", refuse)


def verifier_migration(admin):
    """Descente a 0037 puis remontee : les jetons existants repassent en externe, sans liste (comportement d'avant)."""
    with Session(engine) as session:
        nat_cor_avant = session.execute(text(
            "SELECT actif, suivi_correctif FROM ticket_natures WHERE code = 'correctif_securite'"
        )).first()
    cfg = Config("/app/alembic.ini")
    try:
        command.downgrade(cfg, "0037")
        with Session(engine) as session:
            colonnes = {r[0] for r in session.execute(text(
                "SELECT column_name FROM information_schema.columns WHERE table_name = 'api_tokens'")).all()}
            nombre = session.execute(text("SELECT count(*) FROM api_tokens WHERE nom LIKE :m"), {"m": MARQUEUR + "%"}).scalar()
        verifier("descente a 0037 : colonnes retirees, jetons gardes", "hebergement" not in colonnes
                 and "ips_autorisees" not in colonnes and nombre > 0)
        command.upgrade(cfg, "head")
        with Session(engine) as session:
            lignes = session.execute(text("SELECT hebergement, ips_autorisees FROM api_tokens WHERE nom LIKE :m"),
                                     {"m": MARQUEUR + "%"}).all()
        verifier("remontee : jetons existants en externe, sans liste", lignes
                 and all(h == "externe" and ips is None for h, ips in lignes))
    finally:
        command.upgrade(cfg, "head")
        if nat_cor_avant is not None:
            with Session(engine) as session:
                session.execute(text(
                    "UPDATE ticket_natures SET actif = :a, suivi_correctif = :sc WHERE code = 'correctif_securite'"
                ), {"a": bool(nat_cor_avant[0]), "sc": bool(nat_cor_avant[1])})
                session.commit()


def main():
    try:
        admin = connexion(os.environ.get("TEST_ADMIN_USER", "admin"), os.environ["TEST_ADMIN_PASSWORD"])
        nom_rh = "test_" + MARQUEUR.lower() + "_rh"
        with Session(engine) as session:
            premiere = session.exec(select(Entite).order_by(Entite.id)).first()
            entite_id = premiere.id if premiere else None
        corps = {"username": nom_rh, "password": SECRET_TEST, "role": "rh"}
        if entite_id:
            corps["entites"] = [entite_id]
        statut, _ = appel("POST", "/auth/accounts", corps, cookie=admin)
        cookie_rh = connexion(nom_rh, SECRET_TEST) if statut == 201 else None
        defaut, local = verifier_creation(admin)
        verifier_acces(admin, defaut, local)
        verifier_v1(admin, local)
        verifier_ecran(admin, cookie_rh, defaut, local)
        verifier_base(admin)
        verifier_migration(admin)
    finally:
        nettoyage()
    print(f"ECHECS: {echecs}")
    return int(bool(echecs))


if __name__ == "__main__":
    sys.exit(main())
