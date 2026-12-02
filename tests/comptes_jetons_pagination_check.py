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

"""Controle HTTP et PostgreSQL de la pagination SQL sur GET /v1/comptes et GET /v1/jetons.

Verifie :
- pagination SQL (premiere page par defaut 200, page suivante, parcours complet sans doublon ni omission,
  limite maximale 1000, offset au-dela de la fin, 422 sur parametres invalides) ;
- exactitude de X-Total-Count sur un jeu fictif volumineux (> 200 comptes et > 200 jetons) ;
- requetes SQL bornees (COUNT + ORDER BY LIMIT/OFFSET + 1 seul SELECT IN sur les scopes, pas de N+1) ;
- droits inchanges (403 pour rh, lecture et portee limitee) ;
- minimisation et traces d'audit inchangees ;
- compatibilite des ecrans /auth/accounts et /integrations/tokens (listes completes par defaut).
Donnees fictives, nettoyees dans finally.
"""
from contextlib import contextmanager
from datetime import date, timedelta
import json
import os
import secrets
import sys
import urllib.error
import urllib.request

from sqlalchemy import delete, event, func
from sqlmodel import Session, select

from app.comptes_entites_regles import CHAMPS_COMPTE, CHAMPS_JETON
from app.db import engine
from app.models import Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, AuditLog, Entite, Role
from app.routers import auth as auth_router, integrations as integrations_router

BASE = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
MARQUEUR = "ZZPG" + secrets.token_hex(4).upper()
SECRET_TEST = secrets.token_urlsafe(24)
DOMAINE = MARQUEUR.lower() + ".exemple.test"
VOL_COMPTES = 240
VOL_JETONS = 240
echecs = 0


def verifier(libelle, condition):
    global echecs
    echecs += not condition
    print(("PASS " if condition else "FAIL ") + libelle)


def appel(methode, chemin, corps=None, *, cookie=None, jeton=None, delegation=None, origine=None):
    headers = {"Content-Type": "application/json"}
    if origine:
        headers["Origin"] = origine
    if cookie:
        headers.update({"Cookie": "kikan_session=" + cookie, "X-Kikan-Request": "1"})
    if jeton:
        headers["Authorization"] = "Bearer " + jeton
    if delegation:
        headers["X-Kikan-Delegation"] = delegation
    data = json.dumps(corps).encode() if corps is not None else None
    req = urllib.request.Request(BASE + chemin, data=data, method=methode, headers=headers)
    try:
        rep = urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as err:
        rep = err
    with rep:
        brut = rep.read()
        entetes = {k.lower(): v for k, v in rep.headers.items()}
        if rep.headers.get_content_type() == "application/json":
            return rep.status, json.loads(brut), entetes
        return rep.status, brut.decode("utf-8", errors="replace"), entetes


def connexion(nom, mot_de_passe):
    st, corps, _ = appel("POST", "/auth/login", {"username": nom, "password": mot_de_passe})
    assert st == 200, f"Connexion refusee ({st})"
    return corps["access_token"]


def creer_jeton(admin, nom, droits, *, globale=True, entite_id=None, usage="outil", roles=()):
    corps = {"nom": MARQUEUR + " " + nom, "droits": sorted(droits), "usage": usage,
             "roles_delegants": list(roles), "jours": 1}
    corps.update({"portee_globale": True} if globale else {"entites": [entite_id]})
    st, res, _ = appel("POST", "/integrations/tokens", corps, cookie=admin)
    assert st == 201, f"Creation jeton refusee ({st})"
    return res["id"], res["jeton"]


def creer_compte_api(admin, role, entite_id, suffixe=""):
    nom = "test_" + MARQUEUR.lower() + "_" + role + suffixe
    corps = {"username": nom, "password": SECRET_TEST, "role": role, "email": f"{role}{suffixe}@{DOMAINE}"}
    if role != "informatique":
        corps["entites"] = [entite_id]
    st, _, _ = appel("POST", "/auth/accounts", corps, cookie=admin)
    assert st == 201, f"Creation compte {role} refusee ({st})"
    return connexion(nom, SECRET_TEST)


def deleguer(cookie, token_id):
    st, corps, _ = appel("POST", "/delegations", {"token_id": token_id}, cookie=cookie)
    assert st == 201, f"Delegation refusee ({st})"
    return corps["delegation"]


def dernier_audit():
    with Session(engine) as session:
        return session.exec(select(func.coalesce(func.max(AuditLog.id), 0))).one()


def traces(debut, action):
    with Session(engine) as session:
        return session.exec(select(AuditLog).where(AuditLog.id > debut, AuditLog.action == action)).all()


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


def preparer_volume(entite_id):
    """Insere un jeu fictif volumineux (> 200 comptes et > 200 jetons) directement en base."""
    echeance = date.today() + timedelta(days=30)
    echue = date.today() - timedelta(days=1)
    with Session(engine) as session:
        comptes = [
            Account(
                username=f"test_{MARQUEUR.lower()}_vol_{i:04d}",
                hashed_password="x",
                role=Role.rh if i % 2 else Role.lecture,
                actif=(i % 5 != 0),
                portee_globale=False,
                email=f"vol{i:04d}@{DOMAINE}",
            )
            for i in range(VOL_COMPTES)
        ]
        demandeurs = [
            Account(
                username=f"test_{MARQUEUR.lower()}_dem_{i:02d}",
                hashed_password="x",
                role=Role.demandeur,
                actif=True,
                portee_globale=False,
                email=f"dem{i:02d}@{DOMAINE}",
            )
            for i in range(5)
        ]
        session.add_all(comptes + demandeurs)
        session.flush()
        session.add_all([AccountScope(account_id=c.id, entite_id=entite_id) for c in comptes[::2]])

        jetons = [
            ApiToken(
                nom=f"{MARQUEUR} vol {i:04d}",
                token_hash=f"{MARQUEUR.lower()}{i:052x}",
                prefixe=f"pg{i:06d}",
                source="api",
                droits="assets_lecture",
                portee_globale=(i % 2 == 0),
                mode_strict=True,
                expire_le=echue if i % 11 == 0 else echeance,
                actif=(i % 7 != 0),
                cree_par="admin",
                hebergement="externe",
                ips_autorisees="10.200.0.1/32" if i % 3 == 0 else None,
            )
            for i in range(VOL_JETONS)
        ]
        session.add_all(jetons)
        session.flush()
        session.add_all([ApiTokenScope(token_id=t.id, entite_id=entite_id) for t in jetons if not t.portee_globale])
        session.commit()


def nettoyer():
    with Session(engine) as session:
        tokens = select(ApiToken.id).where(ApiToken.nom.startswith(MARQUEUR))
        comptes = select(Account.id).where(Account.username.startswith("test_" + MARQUEUR.lower() + "_"))
        for requete in (
            delete(ApiDelegation).where(ApiDelegation.token_id.in_(tokens)),
            delete(ApiTokenScope).where(ApiTokenScope.token_id.in_(tokens)),
            delete(ApiToken).where(ApiToken.id.in_(tokens)),
            delete(AccountScope).where(AccountScope.account_id.in_(comptes)),
            delete(Account).where(Account.id.in_(comptes)),
            delete(Entite).where(Entite.code.startswith(MARQUEUR)),
        ):
            session.execute(requete)
        session.commit()


def main():
    admin_user = os.environ.get("TEST_ADMIN_USER", "admin")
    admin_pw = os.environ.get("TEST_ADMIN_PASSWORD", "")
    assert admin_pw, "TEST_ADMIN_PASSWORD requis"

    try:
        admin = connexion(admin_user, admin_pw)
        with Session(engine) as session:
            ent = Entite(code=MARQUEUR + "A", nom=MARQUEUR + " Entite A")
            session.add(ent)
            session.commit()
            entite_id = ent.id

        droits = ["comptes_lecture", "jetons_lecture"]
        _, jeton_global = creer_jeton(admin, "outil global", droits, globale=True, usage="outil")
        _, jeton_limite = creer_jeton(admin, "outil limite", droits, globale=False, entite_id=entite_id, usage="outil")
        tid_ass_glob, tok_ass_glob = creer_jeton(admin, "ass global", droits + ["revues_lecture"], globale=True,
                                                 usage="assistant", roles=("informatique", "rh", "lecture"))
        tid_ass_lim, tok_ass_lim = creer_jeton(admin, "ass limite", droits, globale=False, entite_id=entite_id,
                                               usage="assistant", roles=("informatique",))
        c_it = creer_compte_api(admin, "informatique", entite_id)
        c_rh = creer_compte_api(admin, "rh", entite_id)
        c_lec = creer_compte_api(admin, "lecture", entite_id)
        del_it_lim = deleguer(c_it, tid_ass_lim)
        del_rh = deleguer(c_rh, tid_ass_glob)
        del_lec = deleguer(c_lec, tid_ass_glob)

        preparer_volume(entite_id)

        with Session(engine) as session:
            attendus_comptes = session.exec(
                select(Account.id).where(Account.role != Role.demandeur).order_by(Account.id.asc())
            ).all()
            nb_comptes_ui = int(session.exec(select(func.count(Account.id))).one())
            attendus_jetons = session.exec(select(ApiToken.id).order_by(ApiToken.id.desc())).all()
            nb_comptes = len(attendus_comptes)
            nb_jetons = len(attendus_jetons)

        # 1. GET /v1/comptes : pagination, X-Total-Count, limites, 422, minimisation, audit.
        debut = dernier_audit()
        st, p1, h1 = appel("GET", "/v1/comptes", jeton=jeton_global)
        verifier(f"/v1/comptes defaut : 200 lignes, X-Total-Count={nb_comptes}",
                 st == 200 and isinstance(p1, list) and len(p1) == 200
                 and h1.get("x-total-count") == str(nb_comptes)
                 and [c["id"] for c in p1] == attendus_comptes[:200])
        verifier("/v1/comptes : trace d'audit api_comptes_lus ecrite", len(traces(debut, "api_comptes_lus")) == 1)

        st2, p2, h2 = appel("GET", "/v1/comptes?limit=50&offset=200", jeton=jeton_global)
        verifier("/v1/comptes page suivante (limit=50, offset=200) exacte",
                 st2 == 200 and h2.get("x-total-count") == str(nb_comptes)
                 and [c["id"] for c in p2] == attendus_comptes[200:250])

        tous_comptes = []
        off = 0
        while off < nb_comptes:
            sp, page, hp = appel("GET", f"/v1/comptes?limit=80&offset={off}", jeton=jeton_global)
            assert sp == 200 and hp.get("x-total-count") == str(nb_comptes)
            tous_comptes.extend(page)
            if not page:
                break
            off += len(page)
        verifier("/v1/comptes : parcours complet sans doublon ni trou, ordre id croissant",
                 [c["id"] for c in tous_comptes] == attendus_comptes
                 and all(set(c) == set(CHAMPS_COMPTE) for c in tous_comptes))
        texte_c = json.dumps(tous_comptes)
        verifier("/v1/comptes : minimisation intacte (ni username, ni email, ni hash)",
                 "test_" + MARQUEUR.lower() not in texte_c and DOMAINE not in texte_c
                 and "username" not in texte_c and "hashed_password" not in texte_c)

        st_max, p_max, h_max = appel("GET", "/v1/comptes?limit=1000&offset=0", jeton=jeton_global)
        verifier("/v1/comptes limit=1000 accepte",
                 st_max == 200 and len(p_max) == min(1000, nb_comptes)
                 and h_max.get("x-total-count") == str(nb_comptes))

        st_vide, p_vide, h_vide = appel("GET", f"/v1/comptes?limit=50&offset={nb_comptes + 100}", jeton=jeton_global)
        verifier("/v1/comptes offset au-dela de la fin : [] et X-Total-Count exact",
                 st_vide == 200 and p_vide == [] and h_vide.get("x-total-count") == str(nb_comptes))

        for q in ("limit=0", "limit=-1", "limit=1001", "offset=-1", "offset=2147483648", "limit=abc"):
            st_err, _, _ = appel("GET", "/v1/comptes?" + q, jeton=jeton_global)
            verifier(f"/v1/comptes?{q} -> 422 (recu {st_err})", st_err == 422)

        # 2. GET /v1/jetons : pagination, X-Total-Count, limites, 422, minimisation, audit.
        debut = dernier_audit()
        st, j1, hj1 = appel("GET", "/v1/jetons", jeton=jeton_global)
        verifier(f"/v1/jetons defaut : 200 lignes, X-Total-Count={nb_jetons}",
                 st == 200 and isinstance(j1, list) and len(j1) == 200
                 and hj1.get("x-total-count") == str(nb_jetons)
                 and [j["id"] for j in j1] == attendus_jetons[:200])
        verifier("/v1/jetons : trace d'audit api_jetons_lus ecrite", len(traces(debut, "api_jetons_lus")) == 1)

        st2, j2, hj2 = appel("GET", "/v1/jetons?limit=50&offset=200", jeton=jeton_global)
        verifier("/v1/jetons page suivante (limit=50, offset=200) exacte",
                 st2 == 200 and hj2.get("x-total-count") == str(nb_jetons)
                 and [j["id"] for j in j2] == attendus_jetons[200:250])

        tous_jetons = []
        off = 0
        while off < nb_jetons:
            sp, page, hp = appel("GET", f"/v1/jetons?limit=80&offset={off}", jeton=jeton_global)
            assert sp == 200 and hp.get("x-total-count") == str(nb_jetons)
            tous_jetons.extend(page)
            if not page:
                break
            off += len(page)
        verifier("/v1/jetons : parcours complet sans doublon ni trou, ordre id decroissant",
                 [j["id"] for j in tous_jetons] == attendus_jetons
                 and all(set(j) == set(CHAMPS_JETON) for j in tous_jetons))
        aujourdhui = date.today().isoformat()
        verifier("/v1/jetons : jetons revoques et expires toujours listes, comme avant la pagination",
                 any(j["revoque"] for j in tous_jetons) and any(j["expire_le"] < aujourdhui for j in tous_jetons))
        texte_j = json.dumps(tous_jetons)
        verifier("/v1/jetons : minimisation intacte (ni secret, ni prefixe, ni empreinte, ni liste IP)",
                 jeton_global not in texte_j and "prefixe" not in texte_j and "token_hash" not in texte_j
                 and "ips_autorisees" not in texte_j and "10.200.0.1" not in texte_j and "pg000001" not in texte_j)

        st_max, j_max, hj_max = appel("GET", "/v1/jetons?limit=1000&offset=0", jeton=jeton_global)
        verifier("/v1/jetons limit=1000 accepte",
                 st_max == 200 and len(j_max) == min(1000, nb_jetons)
                 and hj_max.get("x-total-count") == str(nb_jetons))

        st_vide, j_vide, hj_vide = appel("GET", f"/v1/jetons?limit=50&offset={nb_jetons + 100}", jeton=jeton_global)
        verifier("/v1/jetons offset au-dela de la fin : [] et X-Total-Count exact",
                 st_vide == 200 and j_vide == [] and hj_vide.get("x-total-count") == str(nb_jetons))

        for q in ("limit=0", "limit=-1", "limit=1001", "offset=-1", "offset=2147483648", "limit=abc"):
            st_err, _, _ = appel("GET", "/v1/jetons?" + q, jeton=jeton_global)
            verifier(f"/v1/jetons?{q} -> 422 (recu {st_err})", st_err == 422)

        # CORS : une origine autorisee peut lire X-Total-Count (en-tete expose).
        st_o, _, h_o = appel("GET", "/v1/jetons?limit=1", jeton=jeton_global, origine="http://localhost:3000")
        verifier("CORS : X-Total-Count expose a une origine autorisee",
                 st_o == 200 and "x-total-count" in h_o.get("access-control-expose-headers", "").lower())

        # 3. Preuve SQL PostgreSQL : LIMIT/OFFSET en base et pas de N+1 sur les scopes.
        with Session(engine) as session:
            with capturer_sql() as sql_c:
                tot_c, page_c = auth_router.lister_comptes_pagine(session, limit=25, offset=10)
            with capturer_sql() as sql_j:
                tot_j, page_j = integrations_router.lister_jetons_pagine(session, limit=25, offset=10)
        verifier("PostgreSQL lister_comptes_pagine : <= 3 requetes, LIMIT/OFFSET en SQL",
                 tot_c == nb_comptes and len(page_c) == 25 and len(sql_c) <= 3
                 and any("LIMIT" in q and "OFFSET" in q for q in sql_c))
        verifier("PostgreSQL lister_jetons_pagine : <= 3 requetes (pas de N+1), LIMIT/OFFSET en SQL",
                 tot_j == nb_jetons and len(page_j) == 25 and len(sql_j) <= 3
                 and any("LIMIT" in q and "OFFSET" in q for q in sql_j))

        # 4. Compatibilite des ecrans (listes completes par defaut, y compris les comptes demandeurs).
        st_ui_c, ui_c, _ = appel("GET", "/auth/accounts", cookie=admin)
        st_ui_j, ui_j, _ = appel("GET", "/integrations/tokens", cookie=admin)
        verifier("ecran /auth/accounts : liste complete conservee (demandeurs inclus, exclus de /v1)",
                 st_ui_c == 200 and len(ui_c) == nb_comptes_ui and nb_comptes_ui >= nb_comptes + 5
                 and all(c["role"] != "demandeur" for c in tous_comptes))
        verifier("ecran /integrations/tokens : liste complete conservee",
                 st_ui_j == 200 and len(ui_j) == nb_jetons)

        # 5. Droits inchanges : 403 pour rh, lecture et portee limitee (meme avec parametres de pagination).
        refus = [
            ("rh", {"jeton": tok_ass_glob, "delegation": del_rh}),
            ("lecture", {"jeton": tok_ass_glob, "delegation": del_lec}),
            ("outil portee limitee", {"jeton": jeton_limite}),
            ("assistant informatique portee limitee", {"jeton": tok_ass_lim, "delegation": del_it_lim}),
        ]
        for nom, auth in refus:
            for route in ("/v1/comptes?limit=10&offset=0", "/v1/jetons?limit=10&offset=0"):
                st_r, _, _ = appel("GET", route, **auth)
                verifier(f"droits inchanges : {nom} GET {route} -> 403 (recu {st_r})", st_r == 403)
    finally:
        nettoyer()
    print(f"ECHECS: {echecs}")
    return int(bool(echecs))


if __name__ == "__main__":
    sys.exit(main())
