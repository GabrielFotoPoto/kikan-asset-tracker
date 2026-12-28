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

"""Controle HTTP et PostgreSQL de GET /accueil/compteurs sur volume synthetique (audit UX E9, lot 2)."""
from contextlib import contextmanager
from datetime import timedelta
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request

from sqlalchemy import delete, event
from sqlmodel import Session, select

from app.accueil_service import compteurs_accueil
from app.db import engine
from app.docname import jour_local
from app.models import Account, AccountScope, Asset, AssetStatus, Besoin, EmployeeStatus, Entite, Role, User
from app.scope import GLOBAL, expand_scope

BASE = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
MARQUEUR = "ZZAC" + secrets.token_hex(4).upper()
VOL_ACTIFS = 2500
VOL_SALARIES = 600
VOL_BESOINS = 1200
PW = "Perf-Accueil-2026!"
echecs = 0


def verifier(libelle, condition, detail=""):
    global echecs
    echecs += not condition
    print(("PASS " if condition else "FAIL ") + libelle + (f" | {detail}" if detail else ""))


def appel(methode, chemin, corps=None, *, cookie=None):
    headers = {"Content-Type": "application/json"}
    if cookie:
        headers.update({"Cookie": "kikan_session=" + cookie, "X-Kikan-Request": "1"})
    data = json.dumps(corps).encode() if corps is not None else None
    req = urllib.request.Request(BASE + chemin, data=data, method=methode, headers=headers)
    try:
        rep = urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as err:
        rep = err
    with rep:
        brut = rep.read()
        if rep.headers.get_content_type() == "application/json":
            return rep.status, json.loads(brut), len(brut)
        return rep.status, brut.decode("utf-8", errors="replace"), len(brut)


def connexion(nom, mot_de_passe):
    statut, corps, _ = appel("POST", "/auth/login", {"username": nom, "password": mot_de_passe})
    assert statut == 200, f"Connexion refusee pour {nom} ({statut})"
    return corps["access_token"]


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


def preparer_donnees():
    aujourd_hui = jour_local()
    hier = aujourd_hui - timedelta(days=1)
    vieux = aujourd_hui - timedelta(days=90)
    demain = aujourd_hui + timedelta(days=1)
    with Session(engine) as session:
        ent_a = Entite(code=MARQUEUR + "-A", nom=MARQUEUR + " Entite A")
        ent_b = Entite(code=MARQUEUR + "-B", nom=MARQUEUR + " Entite B")
        session.add_all([ent_a, ent_b])
        session.flush()

        statuts_user = (EmployeeStatus.actif, EmployeeStatus.prevu, EmployeeStatus.en_depart, EmployeeStatus.sorti)
        users = []
        for i in range(VOL_SALARIES):
            eid = ent_a.id if i % 3 != 0 else ent_b.id
            users.append(User(
                nom=f"{MARQUEUR}_U{i:04d}",
                prenom="Test",
                matricule=f"{MARQUEUR}{i:05d}",
                entite_id=eid,
                statut=statuts_user[i % len(statuts_user)],
            ))
        session.add_all(users)
        session.flush()

        statuts_besoin = ("demande", "en_preparation", "satisfait", "annule")
        session.add_all([
            Besoin(
                user_id=users[i % len(users)].id,
                type="PC",
                statut=statuts_besoin[i % len(statuts_besoin)],
            )
            for i in range(VOL_BESOINS)
        ])

        statuts_asset = (AssetStatus.stock, AssetStatus.affecte, AssetStatus.rendu, AssetStatus.reforme, AssetStatus.non_restitue)
        dates_ech = (vieux, hier, aujourd_hui, demain, None)
        session.add_all([
            Asset(
                type="PC",
                marque=MARQUEUR,
                modele="M1",
                identifiant_interne=f"{MARQUEUR}-A{i:05d}",
                entite_id=ent_a.id if i % 2 == 0 else ent_b.id,
                statut=statuts_asset[i % len(statuts_asset)],
                echeance_renouvellement=dates_ech[i % len(dates_ech)],
            )
            for i in range(VOL_ACTIFS)
        ])
        session.commit()
        return {"ent_a": ent_a.id, "ent_b": ent_b.id}


def nettoyer(ids):
    with Session(engine) as session:
        comptes = select(Account.id).where(Account.username.startswith("test_" + MARQUEUR.lower()))
        salaries = select(User.id).where(User.matricule.startswith(MARQUEUR))
        for req in (
            delete(AccountScope).where(AccountScope.account_id.in_(comptes)),
            delete(Account).where(Account.id.in_(comptes)),
            delete(Besoin).where(Besoin.user_id.in_(salaries)),
            delete(Asset).where(Asset.marque == MARQUEUR),
            delete(User).where(User.matricule.startswith(MARQUEUR)),
            delete(Entite).where(Entite.id.in_((ids["ent_a"], ids["ent_b"]))),
        ):
            session.exec(req)
        session.commit()


def main():
    admin_user = os.environ.get("TEST_ADMIN_USER", "admin")
    admin_pw = os.environ.get("TEST_ADMIN_PASSWORD", "")
    ids = None
    try:
        ids = preparer_donnees()
        cookie_it = connexion(admin_user, admin_pw)

        nom_lec = "test_" + MARQUEUR.lower() + "_lec"
        nom_rh = "test_" + MARQUEUR.lower() + "_rh"
        st_l, _, _ = appel("POST", "/auth/accounts",
                           {"username": nom_lec, "password": PW, "role": "lecture",
                            "portee_globale": False, "entites": [ids["ent_a"]]}, cookie=cookie_it)
        st_r, _, _ = appel("POST", "/auth/accounts",
                           {"username": nom_rh, "password": PW, "role": "rh",
                            "portee_globale": False, "entites": [ids["ent_a"]]}, cookie=cookie_it)
        verifier("creation des comptes de test lecture et rh cloisonnes", st_l == 201 and st_r == 201, f"{st_l}/{st_r}")
        cookie_lec = connexion(nom_lec, PW)
        cookie_rh = connexion(nom_rh, PW)

        # 1. Comparaison HTTP avec l'ancien calcul (/stats + /renouvellements?horizon_mois=0 + /users) et volume de reponse
        t0 = time.monotonic()
        st_c_it, c_it, taille_c_it = appel("GET", "/accueil/compteurs", cookie=cookie_it)
        duree_c_it = time.monotonic() - t0
        st_s_it, s_it, taille_s_it = appel("GET", "/stats", cookie=cookie_it)
        st_r_it, r_it, taille_r_it = appel("GET", "/renouvellements?horizon_mois=0", cookie=cookie_it)
        st_u_it, u_it, _ = appel("GET", "/users", cookie=cookie_it)

        verifier(
            f"IT : parite exacte avec /stats, /renouvellements et /users ({taille_c_it} o vs {taille_s_it + taille_r_it} o, {duree_c_it:.3f}s)",
            st_c_it == 200 and st_s_it == 200 and st_r_it == 200 and st_u_it == 200
            and set(c_it.keys()) == {"besoins", "retard", "arrivees", "departs"}
            and c_it["besoins"] == s_it["besoins_a_traiter"]
            and c_it["retard"] == r_it["totaux"]["en_retard"]
            and c_it["arrivees"] == sum(1 for u in u_it if u["statut"] == "prevu")
            and c_it["departs"] == sum(1 for u in u_it if u["statut"] == "en_depart")
            and taille_c_it < 200
            and taille_s_it + taille_r_it > 50_000,
            f"compteurs={c_it} stats={s_it.get('besoins_a_traiter')} renouv={r_it.get('totaux', {}).get('en_retard')}",
        )

        # 2. Role lecture cloisonne : parite avec /stats dans sa portee, cles retard/arrivees/departs absentes
        st_c_lec, c_lec, taille_c_lec = appel("GET", "/accueil/compteurs", cookie=cookie_lec)
        st_s_lec, s_lec, _ = appel("GET", "/stats", cookie=cookie_lec)

        verifier(
            "lecture cloisonne entite A : parite stricte avec /stats sur entite A uniquement, retard/arrivees/departs absents",
            st_c_lec == 200 and st_s_lec == 200
            and set(c_lec.keys()) == {"besoins"}
            and "retard" not in c_lec
            and "arrivees" not in c_lec
            and "departs" not in c_lec
            and c_lec["besoins"] == s_lec["besoins_a_traiter"]
            and c_lec["besoins"] < c_it["besoins"]
            and taille_c_lec < 200,
            f"lec={c_lec} it={c_it} stats_lec={s_lec.get('besoins_a_traiter')}",
        )

        # 3. Role rh cloisonne : besoins et retard absents, arrivees et departs bornes a entite A
        st_c_rh, c_rh, taille_c_rh = appel("GET", "/accueil/compteurs", cookie=cookie_rh)
        st_u_rh, u_rh, _ = appel("GET", "/users", cookie=cookie_rh)
        verifier(
            "rh cloisonne entite A : arrivees/departs bornes a A, besoins et retard absents",
            st_c_rh == 200 and st_u_rh == 200
            and set(c_rh.keys()) == {"arrivees", "departs"}
            and "besoins" not in c_rh
            and "retard" not in c_rh
            and c_rh["arrivees"] == sum(1 for u in u_rh if u["statut"] == "prevu")
            and c_rh["departs"] == sum(1 for u in u_rh if u["statut"] == "en_depart")
            and 0 < c_rh["arrivees"] < c_it["arrivees"]
            and 0 < c_rh["departs"] < c_it["departs"]
            and taille_c_rh < 200,
            f"rh={c_rh} it={c_it}",
        )

        # 4. Controle SQL PostgreSQL : uniquement des COUNT(*), jamais de chargement de lignes
        with Session(engine) as session:
            scope_a = expand_scope(session, {ids["ent_a"]})
            with capturer_sql() as sql_it:
                res_sql_it = compteurs_accueil(session, GLOBAL, Role.informatique.value)
            with capturer_sql() as sql_lec:
                res_sql_lec = compteurs_accueil(session, scope_a, Role.lecture.value)
            with capturer_sql() as sql_rh:
                res_sql_rh = compteurs_accueil(session, scope_a, Role.rh.value)

        verifier(
            f"PostgreSQL IT : 5 requetes COUNT(*) et 1 reglage lu par sa cle ({len(sql_it)} requetes)",
            res_sql_it == c_it
            and len(sql_it) == 6   # dont veille CERT-FR et fuites fournisseurs
            and all(("count(" in q.lower() or "from settings" in q.lower()) for q in sql_it)
            and not any(q.upper().startswith("SELECT ASSETS.ID") or q.upper().startswith("SELECT BESOINS.ID") for q in sql_it),
            str(sql_it),
        )
        verifier(
            f"PostgreSQL lecture : 1 requete COUNT(*) uniquement ({len(sql_lec)} requete)",
            res_sql_lec == c_lec
            and len(sql_lec) == 1
            and "count(" in sql_lec[0].lower(),
            str(sql_lec),
        )
        verifier(
            f"PostgreSQL RH : 1 requete COUNT(*) uniquement ({len(sql_rh)} requete)",
            res_sql_rh == c_rh
            and len(sql_rh) == 1
            and "count(" in sql_rh[0].lower(),
            str(sql_rh),
        )
    finally:
        if ids is not None:
            nettoyer(ids)
    print(f"ECHECS: {echecs}")
    return int(bool(echecs))


if __name__ == "__main__":
    sys.exit(main())
