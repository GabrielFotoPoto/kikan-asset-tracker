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

"""Controle reproductible de la compression gzip nginx, des budgets de volume et de la defense BREACH (audit UX E9, lot 3)."""
from datetime import timedelta
import gzip
import json
import os
import re
import secrets
import ssl
import sys
import urllib.error
import urllib.request

from sqlalchemy import delete
from sqlmodel import Session, select

from app.accueil_service import JOURS_SORTIS_RECENTS
from app.db import engine
from app.docname import jour_local
from app.models import (
    Account,
    ApiDelegation,
    ApiToken,
    ApiTokenScope,
    Application,
    Asset,
    AssetStatus,
    Besoin,
    EmployeeStatus,
    Entite,
    User,
    UserApplication,
)

WEB_BASE = os.environ.get("TEST_WEB_URL", "https://web")
WEB_CA_CERT = os.environ.get("TEST_WEB_CA_CERT", "/tmp/kikan-web.crt")
MARQUEUR = "ZZGZ" + secrets.token_hex(4).upper()
VOL_ACTIFS = 2500
VOL_SALARIES = 600
VOL_BESOINS = 1200

BUDGET_ACCUEIL_BRUT = 20_000
BUDGET_ACCUEIL_GZIP = 5_000
BUDGET_COMPTEURS_BRUT = 256
SEUIL_ACTIFS_BRUT_MIN = 400_000
BUDGET_ACTIFS_GZIP = 120_000
BUDGET_ACTIFS_RATIO_MAX = 0.25
SEUIL_GZIP_MIN_LENGTH = 256

EN_TETES_SECURITE = (
    "Strict-Transport-Security",
    "Content-Security-Policy",
    "X-Content-Type-Options",
    "X-Frame-Options",
    "Referrer-Policy",
    "Permissions-Policy",
)

echecs = 0


def verifier(libelle, condition, detail=""):
    global echecs
    echecs += not condition
    print(("PASS " if condition else "FAIL ") + libelle + (f" | {detail}" if detail else ""))


def contexte_tls():
    return ssl.create_default_context(cafile=WEB_CA_CERT)


def appel_web(ctx, methode, chemin, corps=None, *, cookie=None, accept_encoding="gzip", via=None):
    headers = {}
    if accept_encoding is not None:
        headers["Accept-Encoding"] = accept_encoding
    if via:
        headers["Via"] = via
    if cookie:
        headers["Cookie"] = "kikan_session=" + cookie
        headers["X-Kikan-Request"] = "1"
    data = None
    if corps is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(corps).encode("utf-8")
    req = urllib.request.Request(WEB_BASE + chemin, data=data, method=methode, headers=headers)
    try:
        rep = urllib.request.urlopen(req, timeout=60, context=ctx)
    except urllib.error.HTTPError as err:
        rep = err
    with rep:
        fil = rep.read()
        hdrs = rep.headers
        enc = (hdrs.get("Content-Encoding") or "").strip().lower()
        decompr = gzip.decompress(fil) if enc == "gzip" else fil
        return rep.status, hdrs, fil, decompr


def verifier_securite(prefixe, hdrs):
    manquants = [h for h in EN_TETES_SECURITE if not hdrs.get(h)]
    csp = hdrs.get_all("Content-Security-Policy") or []
    verifier(f"{prefixe}: 6 en-tetes de securite presents", not manquants, f"manquants={manquants}")
    verifier(f"{prefixe}: CSP unique", len(csp) == 1, f"nb_csp={len(csp)}")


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

        app_active = Application(nom=MARQUEUR + "-APP", actif=True)
        session.add(app_active)
        session.flush()
        session.add_all([
            UserApplication(user_id=users[idx].id, application_id=app_active.id, acces=True)
            for idx in range(0, 120, 4)
        ])

        statuts_besoin = ("demande", "en_preparation", "satisfait", "annule")
        session.add_all([
            Besoin(user_id=users[i % len(users)].id, type="PC", statut=statuts_besoin[i % len(statuts_besoin)])
            for i in range(VOL_BESOINS)
        ])

        statuts_asset = (
            AssetStatus.stock,
            AssetStatus.affecte,
            AssetStatus.rendu,
            AssetStatus.reforme,
            AssetStatus.non_restitue,
        )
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
        return {
            "ent_a": ent_a.id,
            "ent_b": ent_b.id,
            "app": app_active.id,
            "actifs_lot": [users[300].id, users[301].id, users[302].id],
        }


def nettoyer(ids):
    with Session(engine) as session:
        jetons = select(ApiToken.id).where(ApiToken.nom.startswith("Test BREACH " + MARQUEUR))
        salaries = select(User.id).where(User.matricule.startswith(MARQUEUR))
        for req in (
            delete(ApiDelegation).where(ApiDelegation.token_id.in_(jetons)),
            delete(ApiTokenScope).where(ApiTokenScope.token_id.in_(jetons)),
            delete(ApiToken).where(ApiToken.id.in_(jetons)),
            delete(Account).where(Account.user_id.in_(salaries)),
            delete(UserApplication).where(UserApplication.user_id.in_(salaries)),
            delete(Application).where(Application.id == ids["app"]),
            delete(Besoin).where(Besoin.user_id.in_(salaries)),
            delete(Asset).where(Asset.marque == MARQUEUR),
            delete(User).where(User.matricule.startswith(MARQUEUR)),
            delete(Entite).where(Entite.id.in_((ids["ent_a"], ids["ent_b"]))),
        ):
            session.exec(req)
        session.commit()


def verifier_breach_login(ctx, admin_user, admin_pw):
    st, hdrs, _, decompr = appel_web(
        ctx,
        "POST",
        "/api/auth/login",
        {"username": admin_user, "password": admin_pw},
        accept_encoding="gzip",
        via="1.1 proxy-entreprise",
    )
    corps = json.loads(decompr) if st == 200 else {}
    enc = (hdrs.get("Content-Encoding") or "").strip().lower()
    verifier("login: HTTP 200 via nginx (TLS verifie)", st == 200 and "access_token" in corps, f"st={st}")
    verifier(
        "BREACH /api/auth/login: corps >= seuil gzip mais non compresse",
        len(decompr) >= SEUIL_GZIP_MIN_LENGTH and enc == "",
        f"brut={len(decompr)} o, enc={enc!r}",
    )
    verifier_securite("login", hdrs)
    return corps["access_token"]


def verifier_budget_accueil(ctx, cookie):
    st, hdrs, fil, decompr = appel_web(ctx, "GET", "/api/accueil", cookie=cookie, accept_encoding="gzip")
    corps = json.loads(decompr) if st == 200 else {}
    enc = (hdrs.get("Content-Encoding") or "").strip().lower()
    vary = (hdrs.get("Vary") or "").lower()
    verifier("accueil: HTTP 200 et JSON attendu", st == 200 and {"utilisateurs", "actifs", "compteurs", "departs"}.issubset(corps), f"st={st}")
    verifier("accueil: Content-Encoding gzip et Vary Accept-Encoding", enc == "gzip" and "accept-encoding" in vary, f"enc={enc!r}, vary={vary!r}")
    verifier(
        f"accueil: budget brut < {BUDGET_ACCUEIL_BRUT} o et gzip < {BUDGET_ACCUEIL_GZIP} o",
        len(decompr) < BUDGET_ACCUEIL_BRUT and len(fil) < BUDGET_ACCUEIL_GZIP and len(fil) < len(decompr),
        f"brut={len(decompr)} o, gzip={len(fil)} o",
    )
    verifier_securite("accueil", hdrs)


def verifier_budget_compteurs(ctx, cookie):
    st, hdrs, _, decompr = appel_web(ctx, "GET", "/api/accueil/compteurs", cookie=cookie, accept_encoding="gzip")
    corps = json.loads(decompr) if st == 200 else {}
    enc = (hdrs.get("Content-Encoding") or "").strip().lower()
    verifier("compteurs: HTTP 200 et cles attendues", st == 200 and "besoins" in corps and "retard" in corps, f"st={st}")
    verifier(
        f"compteurs: budget < {BUDGET_COMPTEURS_BRUT} o et sans compression inutile",
        len(decompr) < BUDGET_COMPTEURS_BRUT and enc == "",
        f"brut={len(decompr)} o, enc={enc!r}",
    )


def verifier_gzip_actifs(ctx, cookie):
    st, hdrs, fil, decompr = appel_web(
        ctx,
        "GET",
        "/api/assets",
        cookie=cookie,
        accept_encoding="gzip",
        via="1.1 proxy-entreprise",
    )
    actifs = json.loads(decompr) if st == 200 else []
    enc = (hdrs.get("Content-Encoding") or "").strip().lower()
    vary = (hdrs.get("Vary") or "").lower()
    ratio = len(fil) / len(decompr) if decompr else 1.0
    verifier("assets: HTTP 200 et >= 2500 actifs", st == 200 and len(actifs) >= VOL_ACTIFS, f"st={st}, nb={len(actifs)}")
    verifier(
        "assets: Content-Encoding gzip (y compris avec Via) et Vary Accept-Encoding",
        enc == "gzip" and "accept-encoding" in vary,
        f"enc={enc!r}, vary={vary!r}",
    )
    verifier(
        f"assets: brut > {SEUIL_ACTIFS_BRUT_MIN} o, gzip < {BUDGET_ACTIFS_GZIP} o, ratio < {BUDGET_ACTIFS_RATIO_MAX}",
        len(decompr) > SEUIL_ACTIFS_BRUT_MIN and len(fil) < BUDGET_ACTIFS_GZIP and ratio < BUDGET_ACTIFS_RATIO_MAX,
        f"brut={len(decompr)} o, gzip={len(fil)} o, ratio={ratio:.3f}",
    )
    verifier_securite("assets", hdrs)

    st_id, hdrs_id, fil_id, _ = appel_web(ctx, "GET", "/api/assets", cookie=cookie, accept_encoding="identity")
    enc_id = (hdrs_id.get("Content-Encoding") or "").strip().lower()
    vary_id = (hdrs_id.get("Vary") or "").lower()
    verifier(
        "assets (identity): non compresse mais Vary Accept-Encoding present",
        st_id == 200 and enc_id == "" and "accept-encoding" in vary_id and len(fil_id) == len(decompr),
        f"st={st_id}, enc={enc_id!r}, vary={vary_id!r}, octets={len(fil_id)}",
    )


def verifier_statiques_texte(ctx):
    st, hdrs, fil_html, html_bytes = appel_web(ctx, "GET", "/", accept_encoding="gzip")
    enc = (hdrs.get("Content-Encoding") or "").strip().lower()
    vary = (hdrs.get("Vary") or "").lower()
    verifier(
        "statique HTML (/): gzip actif, Vary present, taille reduite",
        st == 200 and enc == "gzip" and "accept-encoding" in vary and len(fil_html) < len(html_bytes),
        f"brut={len(html_bytes)} o, gzip={len(fil_html)} o",
    )
    verifier_securite("index.html", hdrs)

    html = html_bytes.decode("utf-8", errors="replace")
    js_match = re.search(r'src="(/assets/[^"]+\.js)"', html)
    css_match = re.search(r'href="(/assets/[^"]+\.css)"', html)
    cibles = [("SVG (/favicon.svg)", "/favicon.svg"), ("manifeste (/site.webmanifest)", "/site.webmanifest")]
    if js_match:
        cibles.append((f"JS ({js_match.group(1)})", js_match.group(1)))
    else:
        verifier("index.html reference un bundle JS Vite", False, "introuvable dans /")
    if css_match:
        cibles.append((f"CSS ({css_match.group(1)})", css_match.group(1)))
    else:
        verifier("index.html reference une feuille CSS Vite", False, "introuvable dans /")

    for libelle, chemin in cibles:
        st_s, hdrs_s, fil_s, dec_s = appel_web(ctx, "GET", chemin, accept_encoding="gzip")
        enc_s = (hdrs_s.get("Content-Encoding") or "").strip().lower()
        vary_s = (hdrs_s.get("Vary") or "").lower()
        verifier(
            f"statique {libelle}: gzip actif et taille reduite",
            st_s == 200 and enc_s == "gzip" and "accept-encoding" in vary_s and len(fil_s) < len(dec_s),
            f"st={st_s}, enc={enc_s!r}, brut={len(dec_s)} o, gzip={len(fil_s)} o",
        )


def verifier_binaires_exclus(ctx, cookie):
    binaires = (
        ("PNG (/icon-512.png)", "/icon-512.png", None),
        ("WOFF2 (/polices/space-grotesk-latin-400-normal.woff2)", "/polices/space-grotesk-latin-400-normal.woff2", None),
        ("PDF (/api/stats?format=pdf)", "/api/stats?format=pdf", cookie),
        ("XLSX (/api/stats?format=xlsx)", "/api/stats?format=xlsx", cookie),
    )
    for libelle, chemin, ck in binaires:
        st, hdrs, fil, _ = appel_web(ctx, "GET", chemin, cookie=ck, accept_encoding="gzip")
        enc = (hdrs.get("Content-Encoding") or "").strip().lower()
        verifier(
            f"binaire {libelle}: non compresse par gzip",
            st == 200 and len(fil) > 1000 and enc == "",
            f"st={st}, octets={len(fil)}, enc={enc!r}",
        )


def verifier_breach_jeton_et_delegation(ctx, cookie):
    nom_jeton = f"Test BREACH {MARQUEUR}"
    st, hdrs, _, dec = appel_web(
        ctx,
        "POST",
        "/api/integrations/tokens",
        {
            "nom": nom_jeton,
            "droits": ["assets_lecture"],
            "portee_globale": True,
            "usage": "assistant",
            "roles_delegants": ["informatique"],
        },
        cookie=cookie,
        accept_encoding="gzip",
        via="1.1 proxy-entreprise",
    )
    corps = json.loads(dec) if st == 201 else {}
    enc = (hdrs.get("Content-Encoding") or "").strip().lower()
    verifier(
        "BREACH /api/integrations/tokens: 201 avec jeton kik_ et nom reflechi, >= seuil gzip et non compresse",
        st == 201
        and str(corps.get("jeton", "")).startswith("kik_")
        and corps.get("nom") == nom_jeton
        and len(dec) >= SEUIL_GZIP_MIN_LENGTH
        and enc == "",
        f"st={st}, brut={len(dec)} o, enc={enc!r}",
    )
    verifier_securite("integrations/tokens", hdrs)

    if st != 201 or "id" not in corps:
        return
    st_d, hdrs_d, _, dec_d = appel_web(
        ctx,
        "POST",
        "/api/delegations",
        {"token_id": corps["id"]},
        cookie=cookie,
        accept_encoding="gzip",
        via="1.1 proxy-entreprise",
    )
    corps_d = json.loads(dec_d) if st_d == 201 else {}
    enc_d = (hdrs_d.get("Content-Encoding") or "").strip().lower()
    verifier(
        "BREACH /api/delegations: 201 avec secret de delegation, non compresse",
        st_d == 201 and bool(corps_d.get("delegation")) and enc_d == "",
        f"st={st_d}, brut={len(dec_d)} o, enc={enc_d!r}",
    )
    verifier_securite("delegations", hdrs_d)


def verifier_breach_provision_demandeurs(ctx, cookie, user_ids):
    st, hdrs, _, dec = appel_web(
        ctx,
        "POST",
        "/api/users/comptes-demandeurs-lot",
        {"ids": user_ids, "mode": "mot_de_passe"},
        cookie=cookie,
        accept_encoding="gzip",
        via="1.1 proxy-entreprise",
    )
    corps = json.loads(dec) if st == 201 else {}
    enc = (hdrs.get("Content-Encoding") or "").strip().lower()
    crees = corps.get("crees") or []
    verifier(
        "BREACH /api/users/comptes-demandeurs-lot: 201 avec mots de passe provisoires, >= seuil gzip et non compresse",
        st == 201
        and len(crees) == len(user_ids)
        and all(c.get("mot_de_passe_provisoire") for c in crees)
        and len(dec) >= SEUIL_GZIP_MIN_LENGTH
        and enc == "",
        f"st={st}, brut={len(dec)} o, enc={enc!r}",
    )
    verifier_securite("comptes-demandeurs-lot", hdrs)


def main():
    admin_user = os.environ.get("TEST_ADMIN_USER", "admin")
    admin_pw = os.environ.get("TEST_ADMIN_PASSWORD", "")
    ctx = contexte_tls()
    ids = None
    try:
        ids = preparer_donnees()
        cookie = verifier_breach_login(ctx, admin_user, admin_pw)
        verifier_budget_accueil(ctx, cookie)
        verifier_budget_compteurs(ctx, cookie)
        verifier_gzip_actifs(ctx, cookie)
        verifier_statiques_texte(ctx)
        verifier_binaires_exclus(ctx, cookie)
        verifier_breach_jeton_et_delegation(ctx, cookie)
        verifier_breach_provision_demandeurs(ctx, cookie, ids["actifs_lot"])
    finally:
        if ids is not None:
            nettoyer(ids)

    print(f"\nBilan : {echecs} echec(s)")
    sys.exit(1 if echecs else 0)


if __name__ == "__main__":
    main()
