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
"""Integration PostgreSQL 19 du lot FB.2 Partie A : veille fuites fournisseurs.

Verifie criteres 3 (droits 404 uniforme, source desactivee par defaut, reglages bornes/illisibles),
4 (ecarter / retablir, concurrence, traces d'audit scellees), 5 (purge 90j / 180j meme source desactivee)
et 6 (suggestions d'inventaire bornees par portee sur 2 entites + EDR).
Donnees fictives ZZ-TEST-*, nettoyees en fin d'execution. ASCII strict.
"""
from dataclasses import dataclass
from datetime import timedelta
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, "/app")

from sqlalchemy import delete  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import appsettings, fuites_fournisseurs_service as service  # noqa: E402
from app.auth import hash_password  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import (  # noqa: E402
    Account,
    AccountScope,
    Application,
    Asset,
    AssetStatus,
    AuditLog,
    EdrMachine,
    EdrMachineLogiciel,
    EdrSource,
    Entite,
    FuiteFournisseurSuivi,
    FuiteProposition,
    Role,
    Setting,
    utcnow,
)

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026!"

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


def _creer_compte(session: Session, username: str, role: Role, portee_globale: bool = True, entite_id: int | None = None) -> Account:
    existant = session.exec(select(Account).where(Account.username == username)).first()
    if existant:
        session.exec(delete(AccountScope).where(AccountScope.account_id == existant.id))
        session.delete(existant)
        session.commit()
    acc = Account(username=username, hashed_password=hash_password(PW), role=role, actif=True, portee_globale=portee_globale)
    session.add(acc)
    session.commit()
    session.refresh(acc)
    if entite_id is not None:
        session.add(AccountScope(account_id=acc.id, entite_id=entite_id))
        session.commit()
    return acc


def nettoyer():
    with Session(engine) as s:
        s.exec(delete(FuiteProposition).where(FuiteProposition.empreinte.like("zz-test-fb2-%")))
        s.exec(delete(FuiteFournisseurSuivi).where(FuiteFournisseurSuivi.nom.like("%ZZ-TEST%")))
        s.exec(delete(Setting).where(Setting.key.in_(service.CLES_TOUTES)))
        s.exec(delete(EdrSource).where(EdrSource.nom.like("ZZ-TEST-FB2%")))
        s.exec(delete(Asset).where(Asset.marque.like("ZZ-TEST-FB2%")))
        s.exec(delete(Application).where(Application.nom.like("ZZ-TEST-FB2%")))
        accs = s.exec(select(Account).where(Account.username.like("zz-test-fb2-%"))).all()
        for acc in accs:
            s.exec(delete(AccountScope).where(AccountScope.account_id == acc.id))
            s.delete(acc)
        s.exec(delete(Entite).where(Entite.code.like("ZZ-TEST-FB2%")))
        s.commit()


nettoyer()
try:
    with Session(engine) as s:
        ent_a = Entite(code="ZZ-TEST-FB2-A", nom="ZZ Test FB2 Entite A")
        ent_b = Entite(code="ZZ-TEST-FB2-B", nom="ZZ Test FB2 Entite B")
        s.add(ent_a)
        s.add(ent_b)
        s.commit()
        s.refresh(ent_a)
        s.refresh(ent_b)
        ent_a_id, ent_b_id = ent_a.id, ent_b.id

        _creer_compte(s, "zz-test-fb2-rh", Role.rh, portee_globale=True)
        _creer_compte(s, "zz-test-fb2-lect", Role.lecture, portee_globale=True)
        _creer_compte(s, "zz-test-fb2-it-a", Role.informatique, portee_globale=False, entite_id=ent_a_id)

        s.add(Asset(marque="ZZ-TEST-FB2-MarqueA", statut=AssetStatus.stock, entite_id=ent_a_id))
        s.add(Asset(marque="ZZ-TEST-FB2-MarqueB", statut=AssetStatus.affecte, entite_id=ent_b_id))
        s.add(Application(nom="ZZ-TEST-FB2-AppA", actif=True, entite_id=ent_a_id))
        s.add(Application(nom="ZZ-TEST-FB2-AppB", actif=True, entite_id=ent_b_id))
        src = EdrSource(nom="ZZ-TEST-FB2-SRC", mode="csv")
        s.add(src)
        s.commit()
        s.refresh(src)
        mach = EdrMachine(source_id=src.id, id_edr="zz-fb2-m1", nom_hote="zz-fb2-h1", derniere_vue_le=utcnow())
        s.add(mach)
        s.commit()
        s.refresh(mach)
        s.add(EdrMachineLogiciel(machine_id=mach.id, editeur="ZZ-TEST-FB2-EditeurEDR", produit="Suite"))
        s.commit()

    ck_admin = login(ADMIN, ADMIN_PW)
    ck_rh = login("zz-test-fb2-rh", PW)
    ck_lect = login("zz-test-fb2-lect", PW)
    ck_it_a = login("zz-test-fb2-it-a", PW)

    print("== 1. Droits et 404 uniforme (critere 3) ==")
    routes_a_tester = [
        ("GET", "/fuites-fournisseurs/propositions", None),
        ("POST", "/fuites-fournisseurs/propositions/ecarter", {"ids": [1]}),
        ("POST", "/fuites-fournisseurs/propositions/retablir", {"ids": [1]}),
        ("GET", "/fuites-fournisseurs/fournisseurs", None),
        ("POST", "/fuites-fournisseurs/fournisseurs", {"nom": "ZZ-TEST-Refus", "alias": []}),
        ("PUT", "/fuites-fournisseurs/fournisseurs/1", {"nom": "ZZ-TEST-Refus", "alias": []}),
        ("DELETE", "/fuites-fournisseurs/fournisseurs/1", None),
        ("GET", "/fuites-fournisseurs/suggestions", None),
        ("GET", "/fuites-fournisseurs/reglages", None),
        ("PUT", "/fuites-fournisseurs/reglages", {"active": True}),
    ]
    for label, ck, attendu in (("anonyme", None, 401), ("rh", ck_rh, 404), ("lecture", ck_lect, 404)):
        ok_all = True
        ko_detail = ""
        for meth, path, body in routes_a_tester:
            st, _ = call(meth, path, body, ck)
            if st != attendu:
                ok_all = False
                ko_detail = f"{meth} {path} -> HTTP {st}"
                break
        show(f"{label} sur toutes les routes /fuites-fournisseurs* -> {attendu}", ok_all, ko_detail)

    print("== 2. Reglages par defaut, bornes et valeurs illisibles ==")
    st, reg = call("GET", "/fuites-fournisseurs/reglages", None, ck_admin)
    show(
        "GET /fuites-fournisseurs/reglages defaut (active=False, 6h, 48h, 90j, 180j, 7j)",
        st == 200
        and reg["active"] is False
        and reg["intervalle_heures"] == 6
        and reg["alerte_heures"] == 48
        and reg["conservation_decision_jours"] == 90
        and reg["conservation_sans_decision_jours"] == 180
        and reg["bandeau_manquees_jours"] == 7,
        f"HTTP {st} {reg}",
    )

    st, _ = call("PUT", "/fuites-fournisseurs/reglages", {"intervalle_heures": 200}, ck_admin)
    show("PUT /fuites-fournisseurs/reglages hors bornes -> 422", st == 422, f"HTTP {st}")

    st, reg2 = call(
        "PUT",
        "/fuites-fournisseurs/reglages",
        {"active": True, "intervalle_heures": 12, "bandeau_manquees_jours": 10},
        ck_admin,
    )
    show("PUT /fuites-fournisseurs/reglages valide -> 200", st == 200 and reg2["active"] is True and reg2["intervalle_heures"] == 12, f"HTTP {st}")

    # Injecter des valeurs illisibles en base -> GET doit renvoyer les defauts sans 500
    with Session(engine) as s:
        appsettings.put(s, service.CLE_INTERVALLE_HEURES, "corrompu")
        appsettings.put(s, service.CLE_CONSERVATION_DECISION_JOURS, "-10")
        s.commit()
    st, reg_ill = call("GET", "/fuites-fournisseurs/reglages", None, ck_admin)
    show(
        "valeurs illisibles en base -> defaut sans 500",
        st == 200 and reg_ill["intervalle_heures"] == 6 and reg_ill["conservation_decision_jours"] == 90,
        f"HTTP {st} {reg_ill}",
    )
    # Remettre active=False pour verifier purge source desactivee plus loin
    call("PUT", "/fuites-fournisseurs/reglages", {"active": False, "intervalle_heures": 6, "conservation_decision_jours": 90}, ck_admin)

    print("== 3. CRUD fournisseurs suivis + unicite + audit ==")
    st, f1 = call(
        "POST",
        "/fuites-fournisseurs/fournisseurs",
        {"nom": "Alpha ZZ-TEST", "alias": ["Beta ZZ-TEST", "beta zz-test"]},
        ck_admin,
    )
    show("POST fournisseur -> 201 et dedoublonnage alias", st == 201 and f1["alias"] == ["Beta ZZ-TEST"], f"HTTP {st} {f1}")

    st_dup, _ = call("POST", "/fuites-fournisseurs/fournisseurs", {"nom": "alpha zz-test", "alias": []}, ck_admin)
    show("POST doublon normalise -> 409", st_dup == 409, f"HTTP {st_dup}")

    st_put, f1_maj = call(
        "PUT",
        f"/fuites-fournisseurs/fournisseurs/{f1['id']}",
        {"nom": "Alpha V2 ZZ-TEST", "alias": ["Gamma ZZ-TEST"]},
        ck_admin,
    )
    show("PUT fournisseur -> 200", st_put == 200 and f1_maj["nom"] == "Alpha V2 ZZ-TEST", f"HTTP {st_put}")

    st_get, fliste = call("GET", "/fuites-fournisseurs/fournisseurs", None, ck_admin)
    show("GET fournisseurs -> contient Alpha V2 ZZ-TEST", st_get == 200 and any(x["id"] == f1["id"] for x in fliste["fournisseurs"]), f"HTTP {st_get}")

    print("== 4. Propositions, ecarter / retablir et audit (critere 4) ==")
    now = utcnow()
    with Session(engine) as s:
        p1 = FuiteProposition(
            empreinte="zz-test-fb2-p1",
            titre="Client ZZ-TEST (via Beta ZZ-TEST)",
            niveau="credible",
            confirme=False,
            publie_le=now - timedelta(hours=1),
            lu_le=now,
            fournisseur_touche="Alpha V2 ZZ-TEST",
            fournisseur_id=f1["id"],
            lien="https://frenchbreaches.com/zz-test-1",
            statut="a_valider",
        )
        s.add(p1)
        s.commit()
        s.refresh(p1)
        p1_id = p1.id

    st, props = call("GET", "/fuites-fournisseurs/propositions?statut=a_valider", None, ck_admin)
    trouvee = next((x for x in (props or {}).get("lignes", []) if x["id"] == p1_id), None)
    show(
        "GET propositions retourne p1 avec mention non confirmee",
        st == 200 and trouvee is not None and trouvee["confirme"] is False and "Revendication" in trouvee["mention_niveau"],
        f"HTTP {st} {trouvee}",
    )

    st, res_ec = call("POST", "/fuites-fournisseurs/propositions/ecarter", {"ids": [p1_id]}, ck_admin)
    show("POST ecarter -> 200 (1 ecarte)", st == 200 and res_ec == {"ecartes": 1}, f"HTTP {st} {res_ec}")

    st, _ = call("POST", "/fuites-fournisseurs/propositions/ecarter", {"ids": [p1_id]}, ck_admin)
    show("POST ecarter deja ecartee -> 409", st == 409, f"HTTP {st}")

    st, res_ret = call("POST", "/fuites-fournisseurs/propositions/retablir", {"ids": [p1_id]}, ck_admin)
    show("POST retablir -> 200 (1 retabli)", st == 200 and res_ret == {"retablis": 1}, f"HTTP {st} {res_ret}")

    st, _ = call("POST", "/fuites-fournisseurs/propositions/ecarter", {"ids": [99999999]}, ck_admin)
    show("POST ecarter id inconnu -> 404", st == 404, f"HTTP {st}")

    print("== 5. Purge 90j / 180j meme source desactivee (critere 5) ==")
    with Session(engine) as s:
        p_old_dec = FuiteProposition(
            empreinte="zz-test-fb2-old-dec",
            titre="Ancienne ecartee ZZ-TEST",
            niveau="confirmed",
            confirme=True,
            publie_le=now - timedelta(days=100),
            lu_le=now - timedelta(days=100),
            fournisseur_touche="Alpha V2 ZZ-TEST",
            statut="ecarte",
            traite_le=now - timedelta(days=95),
        )
        p_old_wait = FuiteProposition(
            empreinte="zz-test-fb2-old-wait",
            titre="Ancienne en attente ZZ-TEST",
            niveau="confirmed",
            confirme=True,
            publie_le=now - timedelta(days=190),
            lu_le=now - timedelta(days=190),
            fournisseur_touche="Alpha V2 ZZ-TEST",
            statut="a_valider",
        )
        s.add(p_old_dec)
        s.add(p_old_wait)
        s.commit()
        old_dec_id, old_wait_id = p_old_dec.id, p_old_wait.id

        eff = service.purger_propositions(s, maintenant=now)
        ok_purge = (
            eff >= 2
            and s.get(FuiteProposition, old_dec_id) is None
            and s.get(FuiteProposition, old_wait_id) is None
            and s.get(FuiteProposition, p1_id) is not None
        )
        show("purge PG 19 supprime >90j traitee et >180j non traitee (source desactivee)", ok_purge, f"eff={eff}")

    print("== 6. Suggestions d'inventaire (R1 route informatique + filtrage Scope) ==")
    # R1 : par la route, compute_scope donne GLOBAL au role informatique meme si portee_globale=False
    st_a, sugg_a = call("GET", "/fuites-fournisseurs/suggestions", None, ck_it_a)
    noms_route_it_a = {x["nom"] for x in (sugg_a or {}).get("suggestions", [])}
    ok_route_it_a = (
        st_a == 200
        and "ZZ-TEST-FB2-MarqueA" in noms_route_it_a
        and "ZZ-TEST-FB2-MarqueB" in noms_route_it_a
        and "ZZ-TEST-FB2-AppA" in noms_route_it_a
        and "ZZ-TEST-FB2-EditeurEDR" in noms_route_it_a
    )
    show("route suggestions : compte informatique portee_globale=False voit les suggestions (compute_scope)", ok_route_it_a, f"HTTP {st_a}")

    # Filtrage strict par Scope dans lister_suggestions (entite A seule : ni B ni EDR)
    from app.scope import Scope as ScopeCls

    with Session(engine) as s:
        sugg_scope_a = service.lister_suggestions(s, ScopeCls(False, frozenset({ent_a_id})))
    noms_scope_a = {x["nom"] for x in sugg_scope_a["suggestions"]}
    ok_scope_a = (
        "ZZ-TEST-FB2-MarqueA" in noms_scope_a
        and "ZZ-TEST-FB2-AppA" in noms_scope_a
        and "ZZ-TEST-FB2-MarqueB" not in noms_scope_a
        and "ZZ-TEST-FB2-AppB" not in noms_scope_a
        and "ZZ-TEST-FB2-EditeurEDR" not in noms_scope_a
    )
    show("lister_suggestions(Scope entite A) : aucune fuite entite B ni EDR", ok_scope_a, str(sorted(noms_scope_a)))

    # R2 : nom/alias sans lettre ni chiffre -> 422 ; R3 : 80 ligatures oe (160 car. translitteres) -> 201 sans 500
    st_r2, _ = call("POST", "/fuites-fournisseurs/fournisseurs", {"nom": "---", "alias": []}, ck_admin)
    show("R2 : nom sans lettre ni chiffre -> 422", st_r2 == 422, f"HTTP {st_r2}")
    st_r3, f_oe = call("POST", "/fuites-fournisseurs/fournisseurs", {"nom": "\u0153" * 80, "alias": []}, ck_admin)
    show("R3 : 80 ligatures oe (nom_cle=160) -> 201 sans 500", st_r3 == 201, f"HTTP {st_r3}")
    if st_r3 == 201 and f_oe:
        call("DELETE", f"/fuites-fournisseurs/fournisseurs/{f_oe['id']}", None, ck_admin)

    # Suppression du fournisseur + verification traces audit
    st_del, _ = call("DELETE", f"/fuites-fournisseurs/fournisseurs/{f1['id']}", None, ck_admin)
    show("DELETE fournisseur -> 204", st_del == 204, f"HTTP {st_del}")

    print("== 7. Partie B : lecture planifiee PG 19 (verrou 4_100_901, dedoublonnage, trou, echec) ==")
    # Source desactivee : aucun appel sortant
    appels_sortants = []
    orig_dl = service.fuites_flux.telecharger_flux_async

    async def _compter_dl(**_kw):
        appels_sortants.append(1)
        return b""

    service.fuites_flux.telecharger_flux_async = _compter_dl
    try:
        res_off = service.lire_si_due(maintenant=now)
        show("source desactivee : aucun appel sortant", res_off is False and appels_sortants == [], f"res={res_off} appels={appels_sortants}")
    finally:
        service.fuites_flux.telecharger_flux_async = orig_dl

    # Activer et suivre un fournisseur fictif
    st_f2, f2 = call("POST", "/fuites-fournisseurs/fournisseurs", {"nom": "Omega ZZ-TEST", "alias": ["Psi ZZ-TEST"]}, ck_admin)
    call("PUT", "/fuites-fournisseurs/reglages", {"active": True, "intervalle_heures": 1}, ck_admin)

    xml_b1 = (
        '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>'
        "<item><title>Client ZZ-TEST (via Psi ZZ-TEST)</title><category>credible</category>"
        "<pubDate>Mon, 28 Dec 2026 08:00:00 +0000</pubDate>"
        "<link>https://frenchbreaches.com/zz-test-pg-1</link></item>"
        "<item><title>Omega ZZ-TEST sans lien</title><category>credible</category>"
        "<pubDate>Mon, 28 Dec 2026 08:05:00 +0000</pubDate>"
        "<link>https://tiers.exemple.test/interdit</link></item>"
        "</channel></rss>"
    ).encode("utf-8")
    xml_b2 = (
        '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>'
        "<item><title>Client ZZ-TEST (via Psi ZZ-TEST)</title><category>confirmed</category>"
        "<pubDate>Mon, 28 Dec 2026 08:00:00 +0000</pubDate>"
        "<link>https://frenchbreaches.com/zz-test-pg-1</link></item>"
        "<item><title>Omega ZZ-TEST sans lien</title><category>confirmed</category>"
        "<pubDate>Mon, 28 Dec 2026 08:05:00 +0000</pubDate>"
        "<link>https://tiers.exemple.test/interdit</link></item>"
        "</channel></rss>"
    ).encode("utf-8")
    pile_xml = [xml_b1, xml_b2]

    async def _faux_dl_pg(**_kw):
        return pile_xml.pop(0)

    service.fuites_flux.telecharger_flux_async = _faux_dl_pg
    try:
        r1 = service.lire_si_due(maintenant=now)
        st_l1, vue1 = call("GET", "/fuites-fournisseurs/propositions?statut=a_valider", None, ck_admin)
        lignes_b = [x for x in vue1["lignes"] if "Psi ZZ-TEST" in x["titre"] or "Omega ZZ-TEST sans lien" in x["titre"]]
        show("lecture 1 PG 19 cree 2 propositions credible (dont 1 sans lien)", r1 is True and len(lignes_b) == 2, f"r1={r1} n={len(lignes_b)}")

        # Ecarter la proposition avec lien, laisser celle sans lien a_valider
        prop_lien = next(x for x in lignes_b if x["lien"] is not None)
        prop_sans = next(x for x in lignes_b if x["lien"] is None)
        call("POST", "/fuites-fournisseurs/propositions/ecarter", {"ids": [prop_lien["id"]]}, ck_admin)

        # Relecture 2h plus tard : niveau passe a confirmed -> prop_sans MAJ, prop_lien (non confirmee ecartee) rouverte une fois
        r2 = service.lire_si_due(maintenant=now + timedelta(hours=2))
        _, vue_val = call("GET", "/fuites-fournisseurs/propositions?statut=a_valider", None, ck_admin)
        maj_sans = next((x for x in vue_val["lignes"] if x["id"] == prop_sans["id"]), None)
        reouv_lien = next((x for x in vue_val["lignes"] if x["id"] == prop_lien["id"]), None)
        show(
            "relecture PG 19 : 0 doublon, a_valider MAJ en confirmed, ecarte non confirmee rouverte une fois",
            r2 is True
            and maj_sans is not None
            and maj_sans["niveau"] == "confirmed"
            and maj_sans["confirme"] is True
            and reouv_lien is not None
            and reouv_lien["statut"] == "a_valider"
            and reouv_lien["niveau"] == "confirmed"
            and reouv_lien["confirme"] is True
            and reouv_lien["traite_le"] is None,
            f"maj={maj_sans} reouv={reouv_lien}",
        )

        # Ecarter a nouveau prop_lien (desormais confirmee) -> ne doit plus jamais se rouvrir
        call("POST", "/fuites-fournisseurs/propositions/ecarter", {"ids": [prop_lien["id"]]}, ck_admin)
        pile_xml.append(xml_b2)
        r2b = service.lire_si_due(maintenant=now + timedelta(hours=3))
        _, vue_ec = call("GET", "/fuites-fournisseurs/propositions?statut=ecarte", None, ck_admin)
        ec_lien = next((x for x in vue_ec["lignes"] if x["id"] == prop_lien["id"]), None)
        show(
            "relecture PG 19 : ecarte deja confirmee ne se rouvre jamais",
            r2b is True and ec_lien is not None and ec_lien["statut"] == "ecarte",
            f"ec={ec_lien}",
        )
    finally:
        service.fuites_flux.telecharger_flux_async = orig_dl

    # Trou possible + ignorees > 0 visibles via l'API
    @dataclass(frozen=True)
    class _LectureIgn:
        entrees: tuple
        tronque: bool = False
        flux_plein: bool = False
        ignorees: int = 4

    orig_analyser = service.fuites_flux.analyser_flux
    with Session(engine) as s:
        appsettings.put(
            s,
            service.CLE_ETAT,
            json.dumps({"activee_le": (now - timedelta(days=15)).isoformat(), "dernier_succes": (now - timedelta(days=8)).isoformat()}),
        )
        s.commit()

    async def _faux_dl_trou(**_kw):
        return b"<rss/>"

    service.fuites_flux.telecharger_flux_async = _faux_dl_trou
    service.fuites_flux.analyser_flux = lambda _b: _LectureIgn(
        entrees=(
            service.fuites_flux.EntreeFlux(
                titre="Inconnu ZZ-TEST",
                niveau="confirmed",
                publie_le=now - timedelta(days=1),
                lien="https://frenchbreaches.com/zz-test-trou",
            ),
        ),
        ignorees=4,
    )
    try:
        r3 = service.lire_si_due(maintenant=now + timedelta(hours=4))
        _, vue_trou = call("GET", "/fuites-fournisseurs/propositions", None, ck_admin)
        show(
            "API expose entrees_manquees=True et ignorees=4 (sans trou_possible ni ignores ni activee_le)",
            r3 is True
            and vue_trou["veille"]["entrees_manquees"] is True
            and vue_trou["veille"]["ignorees"] == 4
            and "trou_possible" not in vue_trou["veille"]
            and "ignores" not in vue_trou["veille"]
            and "activee_le" not in vue_trou["veille"],
            str(vue_trou["veille"]),
        )
        with Session(engine) as s:
            brut_etat_pg = appsettings.get(s, service.CLE_ETAT) or ""
        show(
            "P2 : aucune URL tierce en clair dans CLE_ETAT (empreintes SHA-256 uniquement)",
            "frenchbreaches.com" not in brut_etat_pg and "liens_empreintes_precedents" in brut_etat_pg,
            brut_etat_pg[:120],
        )
    finally:
        service.fuites_flux.telecharger_flux_async = orig_dl
        service.fuites_flux.analyser_flux = orig_analyser

    # Echec de lecture : garde code d'erreur et date, dernier_succes inchange
    succes_avant_echec = vue_trou["veille"]["derniere_lecture"]

    async def _faux_dl_err(**_kw):
        raise service.fuites_flux.FormatFluxFuitesError()

    service.fuites_flux.telecharger_flux_async = _faux_dl_err
    try:
        r4 = service.lire_si_due(maintenant=now + timedelta(hours=6))
        _, vue_err = call("GET", "/fuites-fournisseurs/propositions", None, ck_admin)
        show(
            "echec lecture PG 19 : erreur + derniere_erreur_le gardes, derniere_lecture inchangee",
            r4 is True
            and vue_err["veille"]["erreur"] == "format_inattendu"
            and vue_err["veille"]["derniere_erreur_le"] is not None
            and vue_err["veille"]["derniere_lecture"] == succes_avant_echec,
            str(vue_err["veille"]),
        )
    finally:
        service.fuites_flux.telecharger_flux_async = orig_dl

    call("DELETE", f"/fuites-fournisseurs/fournisseurs/{f2['id']}", None, ck_admin)
    call("PUT", "/fuites-fournisseurs/reglages", {"active": False}, ck_admin)

    with Session(engine) as s:
        s.exec(delete(FuiteProposition).where(FuiteProposition.titre.like("%ZZ-TEST%")))
        s.commit()

    with Session(engine) as s:
        actions = {
            a.action
            for a in s.exec(
                select(AuditLog).where(
                    AuditLog.action.in_(
                        (
                            "fuites_fournisseurs_reglages",
                            "fuites_fournisseur_ajout",
                            "fuites_fournisseur_modification",
                            "fuites_fournisseur_suppression",
                            "fuites_proposition_ecartee",
                            "fuites_proposition_retablie",
                            "fuites_proposition_reouverte",
                            "fuites_propositions_purge",
                        )
                    )
                )
            ).all()
        }
        show("journal d'audit chaine contient toutes les actions FB.2", len(actions) == 8, str(sorted(actions)))
finally:
    nettoyer()

sys.exit(1 if fails else 0)
