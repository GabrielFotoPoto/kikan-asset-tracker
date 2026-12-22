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

"""Caractere NUL sur /v1 : 404 identique a un objet inexistant sur le chemin, jamais 500, tickets existants non modifies.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kiktest-api python - < tests/v1_nul_check.py

Donnees fictives marquees ZZNUL (nettoyage en fin de passage). Code de sortie 1 si un test echoue.
"""
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, "/app")

from sqlalchemy import delete  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.apitoken import DROITS  # noqa: E402
from app.confirmation_regles import droits_outil_effectifs  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import ApiToken, ApiTokenScope, Entite, ExternalLink, Ticket, TicketComment  # noqa: E402
from app.openapi_v1 import texte_v1  # noqa: E402

BASE = os.environ.get("TEST_BASE_URL", "http://127.0.0.1:8000")
ADMIN_USER = os.environ["TEST_ADMIN_USER"]
ADMIN_PASS = os.environ["TEST_ADMIN_PASSWORD"]
SPEC = json.loads(texte_v1())
NUL = "ZZNUL%00X"
ok_count = 0
fail_count = 0


def show(label, cond, detail=""):
    global ok_count, fail_count
    if cond:
        ok_count += 1
        print(f"PASS  {label}")
    else:
        fail_count += 1
        print(f"FAIL  {label} -- {str(detail)[:600]}")


def appel(methode, chemin, corps=None, jeton=None, brut=None, type_contenu="application/json"):
    donnees = brut if brut is not None else (json.dumps(corps).encode("utf-8") if corps is not None else None)
    entetes = {"Content-Type": type_contenu} if donnees is not None else {}
    if jeton:
        entetes["Authorization"] = f"Bearer {jeton}"
    req = urllib.request.Request(BASE + chemin, data=donnees, headers=entetes, method=methode)
    try:
        with urllib.request.urlopen(req, timeout=60) as rep:
            return rep.status, rep.read()
    except urllib.error.HTTPError as err:
        return err.code, err.read()


def creer_jeton(admin, nom, droits):
    statut, corps = appel("POST", "/integrations/tokens", {
        "nom": nom, "source": "zznul", "droits": droits, "portee_globale": True, "entites": [], "jours": 1}, admin)
    assert statut in (200, 201), (statut, corps[:300])
    return json.loads(corps)["jeton"]


def resoudre(schema):
    while "$ref" in schema:
        schema = SPEC["components"]["schemas"][schema["$ref"].rsplit("/", 1)[1]]
    for cle in ("anyOf", "oneOf", "allOf"):
        if cle in schema:
            return resoudre(next((x for x in schema[cle] if x.get("type") != "null"), schema[cle][0]))
    return schema


def exemple(schema, profondeur=0):
    s = resoudre(schema)
    if "enum" in s:
        return s["enum"][0]
    if "const" in s:
        return s["const"]
    t = s.get("type")
    if t == "object" or "properties" in s:
        return {k: exemple(v, profondeur + 1) for k, v in s.get("properties", {}).items()
                if k in s.get("required", []) and profondeur < 4}
    if t == "array":
        return [exemple(s.get("items", {}), profondeur + 1)]
    if t in ("integer", "number"):
        return 1
    if t == "boolean":
        return False
    return "2026-01-01" if s.get("format") == "date" else "autre"


def operations():
    for chemin, ops in SPEC["paths"].items():
        for methode, op in ops.items():
            contenu = op.get("requestBody", {}).get("content", {})
            json_ = contenu.get("application/json")
            yield methode.upper(), chemin, op.get("parameters", []), json_["schema"] if json_ else None, "multipart/form-data" in contenu


# Aucun champ obligatoire au contrat, mais la route refuse un corps vide avant de chercher l'objet.
CORPS_MINIMAL = {("PUT", "/v1/tickets/{reference}/correctif"): {"titre": "ZZNUL"}}


def url(chemin, params, nom_nul=None, valeur=NUL):
    for p in params:
        if p["in"] == "path":
            entier = resoudre(p["schema"]).get("type") == "integer"
            chemin = chemin.replace("{%s}" % p["name"], valeur if p["name"] == nom_nul else ("999999999" if entier else "ZZNUL-ABSENT"))
    return chemin


def fichier():
    corps = (b'--zz\r\nContent-Disposition: form-data; name="file"; filename="a.txt"\r\n'
             b"Content-Type: text/plain\r\n\r\nbonjour\r\n--zz--\r\n")
    return {"brut": corps, "type_contenu": "multipart/form-data; boundary=zz"}


def nettoyer():
    with Session(engine) as s:
        jetons = select(ApiToken.id).where(ApiToken.nom.startswith("ZZNUL"))
        tickets = select(ExternalLink.kikan_id).where(ExternalLink.systeme.startswith("zznul"), ExternalLink.objet == "ticket")
        s.exec(delete(TicketComment).where(TicketComment.ticket_id.in_(tickets)))
        s.exec(delete(Ticket).where(Ticket.id.in_(tickets)))
        s.exec(delete(ExternalLink).where(ExternalLink.systeme.startswith("zznul")))
        s.exec(delete(ApiTokenScope).where(ApiTokenScope.token_id.in_(jetons)))
        s.exec(delete(ApiToken).where(ApiToken.nom.startswith("ZZNUL")))
        s.exec(delete(Entite).where(Entite.code == "ZZNUL"))
        s.commit()


def etat(reference):
    with Session(engine) as s:
        t = s.exec(select(Ticket).where(Ticket.reference == reference)).one()
        n = len(s.exec(select(TicketComment.id).where(TicketComment.ticket_id == t.id)).all())
        return (t.titre, t.description, t.statut, t.criticite, n)


def essais(admin):
    jeton = creer_jeton(admin, "ZZNUL complet", sorted(droits_outil_effectifs(set(DROITS))))
    pauvre = creer_jeton(admin, "ZZNUL pauvre", ["assets_lecture"])

    # 1. Chemin : meme reponse que pour un objet inexistant, sur chaque route a identifiant texte.
    for methode, chemin, params, schema, multipart in operations():
        noms = [p["name"] for p in params if p["in"] == "path" and resoudre(p["schema"]).get("type") != "integer"]
        for nom in noms:
            corps = fichier() if multipart else {"corps": CORPS_MINIMAL.get((methode, chemin), exemple(schema))} if schema else {}
            avec = appel(methode, url(chemin, params, nom), jeton=jeton, **corps)
            sans = appel(methode, url(chemin, params), jeton=jeton, **corps)
            if methode == "PUT" and nom == "id_externe":
                show(f"{methode} {chemin} NUL -> 422", avec[0] in (403, 422), avec)
            else:
                show(f"{methode} {chemin} NUL -> comme inexistant ({sans[0]})", avec == sans and avec[0] < 500, (avec, sans))
                if "{reference}" in chemin and avec[0] != 403:
                    show(f"{methode} {chemin} NUL -> 404", avec[0] == 404, avec)

    # 2. Authentification et droits : inchanges.
    s, _ = appel("GET", f"/v1/tickets/{NUL}")
    show("sans jeton -> 401", s == 401, s)
    s, _ = appel("GET", f"/v1/tickets/{NUL}", jeton=pauvre)
    show("jeton sans le droit -> 403", s == 403, s)

    # Liste sans identifiant et sans parametre texte libre : le balayage plus bas ne la vise pas.
    s, r = appel("GET", "/v1/correctifs/avis?statut=a%00b", jeton=jeton)
    show("GET /v1/correctifs/avis NUL -> 422", s == 422 and "NUL" in r.decode("utf-8"), (s, r))

    # 3. Rejeu et mise a jour d'un ticket existant : 422, rien de modifie.
    corps = {"nature_code": "autre", "titre": "ZZNUL ticket", "entite_code": "ZZNUL"}
    s, r = appel("PUT", "/v1/tickets/ZZNUL-1", corps, jeton)
    assert s in (200, 201), (s, r)
    ref = json.loads(r)["reference"]
    avant = etat(ref)
    for champ in ("titre", "description", "nature_code", "criticite", "demandeur_email", "demandeur_matricule",
                  "demandeur_id_externe", "asset_id_externe", "asset_identifiant"):
        s, r = appel("PUT", "/v1/tickets/ZZNUL-1", {**corps, champ: "ZZ\x00NUL"}, jeton)
        show(f"rejeu PUT {champ} avec NUL -> 422 ou inchange",
             s == 422 or (s == 200 and json.loads(r)["resultat"] == "inchange"), (s, r))
    s, r = appel("PUT", "/v1/tickets/ZZNUL-2", {**corps, "titre": "ZZNUL mail\x00 recu"}, jeton)
    show("creation avec NUL dans le titre : nettoye, ticket non perdu", s in (200, 201), (s, r))
    s, r = appel("PUT", "/v1/tickets/ZZNUL-1", corps, jeton)
    show("rejeu PUT sans NUL -> reponse normale", s == 200 and json.loads(r)["resultat"] == "inchange", (s, r))
    for suite, c in (("statut", {"statut": "en_cours\x00"}), ("commentaires", {"contenu": "ZZ\x00"}),
                     ("securite/niveau", {"niveau": "faible\x00"})):
        s, r = appel("POST", f"/v1/tickets/{ref}/{suite}", c, jeton)
        show(f"POST {suite} avec NUL -> 422", s in (403, 422), (s, r))
    mail = b'{"contenu":"ZZ\\u0000"}'
    for type_contenu in ("application/JSON", "Application/Json; charset=utf-8", "application/problem+json"):
        s, r = appel("POST", f"/v1/tickets/{ref}/commentaires", jeton=jeton, brut=mail, type_contenu=type_contenu)
        show(f"commentaire avec NUL en {type_contenu} -> 422", s == 422, (s, r))
    s, r = appel("POST", f"/v1/tickets/{ref}/commentaires", brut=mail)
    show("commentaire avec NUL sans jeton -> 401", s == 401, (s, r))
    show("ticket inchange", etat(ref) == avant, (avant, etat(ref)))

    # 4. Balayage de tous les parametres et champs texte : jamais 500.
    rates, total = [], 0
    for methode, chemin, params, schema, _ in operations():
        base = exemple(schema) if schema else None
        cibles = [(url(chemin, params) + f"?{p['name']}=a%00b", base) for p in params
                  if p["in"] == "query" and resoudre(p["schema"]).get("type") == "string"]
        for champ, prop in (resoudre(schema).get("properties", {}) if schema else {}).items():
            st = resoudre(prop)
            if st.get("type") == "string" and "enum" not in st and not st.get("format"):
                cibles.append((url(chemin, params), {**base, champ: "a\x00b"}))
        # Simulation partout ou la route la propose : le balayage ne doit rien laisser dans la base de test.
        simulation = any(p["in"] == "query" and p["name"] == "dry_run" for p in params)
        for cible, c in cibles:
            if simulation:
                cible += ("&" if "?" in cible else "?") + "dry_run=true"
            total += 1
            s, _ = appel(methode, cible, c, jeton)
            if s >= 500:
                rates.append((s, methode, chemin, cible, c))
    show(f"balayage {total} essais sans 500", total > 100 and not rates, rates)


def main():
    nettoyer()
    s, r = appel("POST", "/auth/login", {"username": ADMIN_USER, "password": ADMIN_PASS})
    assert s == 200, s
    with Session(engine) as session:
        session.add(Entite(code="ZZNUL", nom="ZZNUL Entite"))
        session.commit()
    try:
        essais(json.loads(r)["access_token"])
    finally:
        nettoyer()
    print(f"PASS={ok_count} FAIL={fail_count}")
    sys.exit(1 if fail_count else 0)


main()
