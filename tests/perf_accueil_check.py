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

"""Controle HTTP, budget de taille et SQL PostgreSQL de GET /accueil sur volume synthetique (audit UX E9, lot 1)."""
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

from app.accueil_service import JOURS_SORTIS_RECENTS, LIMITE_DEPARTS_ACCUEIL, tableau_de_bord_accueil
from app.db import engine
from app.docname import jour_local
from app.models import (
    Account,
    AccountScope,
    Application,
    Asset,
    AssetStatus,
    Besoin,
    EmployeeStatus,
    Entite,
    Role,
    User,
    UserApplication,
)
from app.scope import GLOBAL, expand_scope
from app.vue_salarie import CHAMPS_ACCUEIL_DETAIL, CHAMPS_ACCUEIL_LECTURE

BASE = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
MARQUEUR = "ZZAD" + secrets.token_hex(4).upper()
VOL_ACTIFS = 2500
VOL_SALARIES = 600
VOL_BESOINS = 1200
BUDGET_OCTETS_ACCUEIL = 20_000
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
    vieux = aujourd_hui - timedelta(days=120)
    demain = aujourd_hui + timedelta(days=1)
    with Session(engine) as session:
        ent_a = Entite(code=MARQUEUR + "-A", nom=MARQUEUR + " Entite A")
        ent_b = Entite(code=MARQUEUR + "-B", nom=MARQUEUR + " Entite B")
        session.add_all([ent_a, ent_b])
        session.flush()

        # 600 salaries : 120 en_depart (80 sur A, 40 sur B), 120 sortis recents (< 90j),
        # 30 sortis anciens (> 90j), 10 sortis sans date, le reste actif.
        users = []
        for i in range(VOL_SALARIES):
            eid = ent_a.id if i % 3 != 0 else ent_b.id
            if i < 120:
                statut = EmployeeStatus.en_depart
                ds = aujourd_hui + timedelta(days=(i % 60) - 5) if i % 10 != 0 else None
            elif i < 240:
                statut = EmployeeStatus.sorti
                ds = aujourd_hui - timedelta(days=(i - 120) % JOURS_SORTIS_RECENTS)
            elif i < 270:
                statut = EmployeeStatus.sorti
                ds = vieux
            elif i < 280:
                statut = EmployeeStatus.sorti
                ds = None
            elif 320 <= i < 380:
                statut = EmployeeStatus.prevu
                ds = None
            else:
                statut = EmployeeStatus.actif
                ds = None
            users.append(User(
                nom=f"{MARQUEUR}_U{i:04d}",
                prenom="Test",
                matricule=f"{MARQUEUR}{i:05d}",
                entite_id=eid,
                statut=statut,
                date_sortie=ds,
            ))
        session.add_all(users)
        session.flush()

        app_active = Application(nom=MARQUEUR + "-APP-ON", actif=True)
        app_inactive = Application(nom=MARQUEUR + "-APP-OFF", actif=False)
        session.add_all([app_active, app_inactive])
        session.flush()

        # Acces sur salaries sortis, en_depart et actifs (anomalies + normaux)
        acces = []
        for idx in range(0, 200, 4):
            acces.append(UserApplication(user_id=users[idx].id, application_id=app_active.id, acces=True))
        for idx in range(280, 320, 4):
            acces.append(UserApplication(user_id=users[idx].id, application_id=app_inactive.id, acces=True))
        session.add_all(acces)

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
        ent_acc = Entite(code=MARQUEUR + "-ACC", nom=MARQUEUR + " Accents")
        session.add(ent_acc)
        session.flush()
        # Cas de tri PostgreSQL avec accents (lecture sans date_sortie : ordre attendu ecrit en dur
        # Eloise < Emile < Eve < Zachary < Zoe, independant de la collation de la base).
        session.add_all([
            User(
                nom="\u00c9mile", prenom="Paul", matricule=MARQUEUR + "-ACC1",
                entite_id=ent_acc.id, statut=EmployeeStatus.en_depart, date_sortie=demain,
            ),
            User(
                nom="Zo\u00e9", prenom="Alice", matricule=MARQUEUR + "-ACC2",
                entite_id=ent_acc.id, statut=EmployeeStatus.en_depart, date_sortie=hier,
            ),
            User(
                nom="\u00c9lo\u00efse", prenom="Claire", matricule=MARQUEUR + "-ACC3",
                entite_id=ent_acc.id, statut=EmployeeStatus.en_depart, date_sortie=aujourd_hui + timedelta(days=5),
            ),
            User(
                nom="Zachary", prenom="Leo", matricule=MARQUEUR + "-ACC4",
                entite_id=ent_acc.id, statut=EmployeeStatus.en_depart, date_sortie=demain,
            ),
            User(
                nom="Eve", prenom="Nora", matricule=MARQUEUR + "-ACC5",
                entite_id=ent_acc.id, statut=EmployeeStatus.en_depart, date_sortie=demain,
            ),
        ])
        session.commit()
        return {
            "ent_a": ent_a.id,
            "ent_b": ent_b.id,
            "ent_acc": ent_acc.id,
            "app_on": app_active.id,
            "app_off": app_inactive.id,
        }


def nettoyer(ids):
    with Session(engine) as session:
        comptes = select(Account.id).where(Account.username.startswith("test_" + MARQUEUR.lower()))
        salaries = select(User.id).where(User.matricule.startswith(MARQUEUR))
        for req in (
            delete(AccountScope).where(AccountScope.account_id.in_(comptes)),
            delete(Account).where(Account.id.in_(comptes)),
            delete(UserApplication).where(UserApplication.user_id.in_(salaries)),
            delete(Application).where(Application.id.in_((ids["app_on"], ids["app_off"]))),
            delete(Besoin).where(Besoin.user_id.in_(salaries)),
            delete(Asset).where(Asset.marque == MARQUEUR),
            delete(User).where(User.matricule.startswith(MARQUEUR)),
            delete(Entite).where(Entite.id.in_((ids["ent_a"], ids["ent_b"], ids["ent_acc"]))),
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

        # 1. Parite HTTP complete et budget de taille de reponse face a /users + /assets
        t0 = time.monotonic()
        st_acc, acc_it, taille_acc_it = appel("GET", "/accueil", cookie=cookie_it)
        duree_acc_it = time.monotonic() - t0
        st_u, users_it, taille_u = appel("GET", "/users", cookie=cookie_it)
        st_a, assets_it, taille_a = appel("GET", "/assets", cookie=cookie_it)
        st_s, stats_it, _ = appel("GET", "/stats", cookie=cookie_it)
        st_r, renouv_it, _ = appel("GET", "/renouvellements?horizon_mois=0", cookie=cookie_it)
        st_an, anom_it, _ = appel("GET", "/revues/anomalies", cookie=cookie_it)

        seuil_iso = (jour_local() - timedelta(days=JOURS_SORTIS_RECENTS)).isoformat()
        exp_en_dep = sum(1 for u in users_it if u["statut"] == "en_depart")
        exp_prevu = sum(1 for u in users_it if u["statut"] == "prevu")
        exp_sortis_rec = sum(
            1 for u in users_it
            if u["statut"] == "sorti" and u.get("date_sortie") and u["date_sortie"] >= seuil_iso
        )
        verifier(
            f"IT : parite exacte et budget taille ({taille_acc_it} o vs {taille_u + taille_a} o, {duree_acc_it:.3f}s)",
            st_acc == 200 and st_u == 200 and st_a == 200 and st_s == 200 and st_r == 200 and st_an == 200
            and acc_it["utilisateurs"] == {"total": len(users_it), "en_depart": exp_en_dep}
            and acc_it["actifs"] == {
                "total": len(assets_it),
                "affecte": sum(1 for a in assets_it if a["statut"] == "affecte"),
                "stock": sum(1 for a in assets_it if a["statut"] == "stock"),
            }
            and acc_it["compteurs"] == {
                "besoins": stats_it["besoins_a_traiter"],
                "retard": renouv_it["totaux"]["en_retard"],
                "arrivees": exp_prevu,
                "departs": exp_en_dep,
                "anomalies": anom_it["count"],
            }
            and acc_it["departs"]["limite"] == LIMITE_DEPARTS_ACCUEIL
            and len(acc_it["departs"]["en_depart"]) == LIMITE_DEPARTS_ACCUEIL
            and acc_it["departs"]["en_depart_total"] == exp_en_dep
            and exp_en_dep > LIMITE_DEPARTS_ACCUEIL
            and len(acc_it["departs"]["sortis_recents"]) == LIMITE_DEPARTS_ACCUEIL
            and acc_it["departs"]["sortis_recents_total"] == exp_sortis_rec
            and exp_sortis_rec > LIMITE_DEPARTS_ACCUEIL
            and taille_acc_it < BUDGET_OCTETS_ACCUEIL
            and taille_u + taille_a > 400_000,
            f"taille={taille_acc_it}/{taille_u + taille_a} u={acc_it.get('utilisateurs')} a={acc_it.get('actifs')} c={acc_it.get('compteurs')}",
        )

        # 2. Role lecture cloisonne entite A : minimisation, borne 50, parite et taille reduite
        st_lec, acc_lec, taille_acc_lec = appel("GET", "/accueil", cookie=cookie_lec)
        _, users_lec, _ = appel("GET", "/users", cookie=cookie_lec)
        _, assets_lec, _ = appel("GET", "/assets", cookie=cookie_lec)
        _, anom_lec, _ = appel("GET", "/revues/anomalies", cookie=cookie_lec)
        verifier(
            f"lecture cloisonne A : parite, cles absentes (retard, arrivees, departs, sortis_recents, date_sortie) et budget ({taille_acc_lec} o)",
            st_lec == 200
            and acc_lec["utilisateurs"] == {
                "total": len(users_lec),
                "en_depart": sum(1 for u in users_lec if u["statut"] == "en_depart"),
            }
            and acc_lec["actifs"] == {
                "total": len(assets_lec),
                "affecte": sum(1 for a in assets_lec if a["statut"] == "affecte"),
                "stock": sum(1 for a in assets_lec if a["statut"] == "stock"),
            }
            and set(acc_lec["compteurs"].keys()) == {"besoins", "anomalies"}
            and "retard" not in acc_lec["compteurs"]
            and "arrivees" not in acc_lec["compteurs"]
            and "departs" not in acc_lec["compteurs"]
            and acc_lec["compteurs"]["anomalies"] == anom_lec["count"]
            and set(acc_lec["departs"].keys()) == {"limite", "en_depart", "en_depart_total"}
            and len(acc_lec["departs"]["en_depart"]) == LIMITE_DEPARTS_ACCUEIL
            and all(set(u.keys()) == set(CHAMPS_ACCUEIL_LECTURE) for u in acc_lec["departs"]["en_depart"])
            and taille_acc_lec < BUDGET_OCTETS_ACCUEIL,
            f"lec_c={acc_lec.get('compteurs')} lec_d_keys={sorted(acc_lec.get('departs', {}).keys())}",
        )

        # 3. Role RH cloisonne entite A : besoins et retard absents, arrivees/departs/anomalies et sortis presents
        st_rh, acc_rh, taille_acc_rh = appel("GET", "/accueil", cookie=cookie_rh)
        exp_prevu_a = sum(1 for u in users_lec if u["statut"] == "prevu")
        exp_dep_a = sum(1 for u in users_lec if u["statut"] == "en_depart")
        verifier(
            f"RH cloisonne A : besoins et retard absents, arrivees/departs, sortis_recents et date_sortie presents ({taille_acc_rh} o)",
            st_rh == 200
            and acc_rh["utilisateurs"] == acc_lec["utilisateurs"]
            and acc_rh["actifs"] == acc_lec["actifs"]
            and set(acc_rh["compteurs"].keys()) == {"arrivees", "departs", "anomalies"}
            and acc_rh["compteurs"]["arrivees"] == exp_prevu_a
            and acc_rh["compteurs"]["departs"] == exp_dep_a
            and acc_rh["compteurs"]["anomalies"] == anom_lec["count"]
            and len(acc_rh["departs"]["sortis_recents"]) == LIMITE_DEPARTS_ACCUEIL
            and acc_rh["departs"]["sortis_recents_total"] > LIMITE_DEPARTS_ACCUEIL
            and all(set(u.keys()) == set(CHAMPS_ACCUEIL_DETAIL) for u in acc_rh["departs"]["en_depart"])
            and taille_acc_rh < BUDGET_OCTETS_ACCUEIL,
            f"rh_c={acc_rh.get('compteurs')}",
        )

        # 4. Controle SQL PostgreSQL : uniquement GROUP BY / COUNT / LIMIT, aucune lecture non bornee
        with Session(engine) as session:
            scope_a = expand_scope(session, {ids["ent_a"]})
            with capturer_sql() as sql_it:
                res_sql_it = tableau_de_bord_accueil(session, GLOBAL, Role.informatique.value)
            with capturer_sql() as sql_lec:
                res_sql_lec = tableau_de_bord_accueil(session, scope_a, Role.lecture.value)
            with capturer_sql() as sql_rh:
                res_sql_rh = tableau_de_bord_accueil(session, scope_a, Role.rh.value)

        verifier(
            f"PostgreSQL IT : agregats SQL + LIMIT 50 ({len(sql_it)} requetes, aucune lecture non bornee)",
            res_sql_it == acc_it
            and len(sql_it) == 12   # dont veille CERT-FR, fuites fournisseurs et duree des sortis recents : chaque reglage lu par sa cle
            and sum("group by" in q.lower() for q in sql_it) == 2
            and sum("limit" in q.lower() for q in sql_it) == 2
            and all(("count(" in q.lower() or "limit" in q.lower() or "from settings" in q.lower()) for q in sql_it),
            str(sql_it),
        )
        verifier(
            f"PostgreSQL lecture : pas de requete retard ni sortis_recents ({len(sql_lec)} requetes)",
            res_sql_lec == acc_lec
            and len(sql_lec) == 5
            and all(("count(" in q.lower() or "limit" in q.lower()) for q in sql_lec),
            str(sql_lec),
        )
        verifier(
            f"PostgreSQL RH : pas de requete besoins ni retard ({len(sql_rh)} requetes)",
            res_sql_rh == acc_rh
            and len(sql_rh) == 7
            and all(("count(" in q.lower() or "limit" in q.lower() or "from settings" in q.lower()) for q in sql_rh),
            str(sql_rh),
        )

        # 5. Tri PostgreSQL avec accents (independant de la collation de la base) : ordre attendu ecrit en dur
        nom_acc = "test_" + MARQUEUR.lower() + "_acc"
        st_acc_c, _, _ = appel("POST", "/auth/accounts",
                               {"username": nom_acc, "password": PW, "role": "lecture",
                                "portee_globale": False, "entites": [ids["ent_acc"]]}, cookie=cookie_it)
        cookie_acc = connexion(nom_acc, PW) if st_acc_c == 201 else None
        st_tri, acc_tri, _ = appel("GET", "/accueil", cookie=cookie_acc) if cookie_acc else (0, {}, 0)
        noms_tri = [u["nom"] for u in (acc_tri.get("departs") or {}).get("en_depart", [])]
        attendus_tri = ["\u00c9lo\u00efse", "\u00c9mile", "Eve", "Zachary", "Zo\u00e9"]
        verifier(
            "PostgreSQL tri accents (lecture) : Eloise < Emile < Eve < Zachary < Zoe",
            st_acc_c == 201 and st_tri == 200 and noms_tri == attendus_tri,
            f"obtenu={noms_tri!r}",
        )
    finally:
        if ids is not None:
            nettoyer(ids)

    print(f"\nResultat : {'SUCCES' if echecs == 0 else str(echecs) + ' echec(s)'}")
    sys.exit(1 if echecs else 0)


if __name__ == "__main__":
    main()
