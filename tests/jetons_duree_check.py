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

"""Duree maximale des jetons d'API : 365 jours (creation, modification, migration 0037).

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/jetons_duree_check.py

Creation par l'ecran (route /integrations/tokens) a 365 et 366 jours, pour un jeton outil et un jeton assistant ; aucune
route de modification ne change l'echeance ; garde du modele sur PostgreSQL ; un porteur de jeton /v1 ne cree pas de jeton ;
migration 0037 rejouee sur des jetons fictifs ZZJD (ancien, recent, expire, sous la borne). Nettoyage des jetons et traces
crees ici. Donnees fictives seulement. Code de sortie 1 si un test echoue. Ce fichier reste en ASCII.
"""
import importlib.util
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, "/app")

from sqlalchemy import text  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.db import engine  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.jetons_duree import DUREE_HORS_BORNES, DUREE_MAX_JOURS, EcheanceInterdite  # noqa: E402
from app.models import ApiToken, AuditLog  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
MARQUEUR = "ZZJD"
ACTION = "jeton_api_echeance_raccourcie"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:170] if detail else ""))


def j(method, path, payload=None, token=None):
    h = {"Content-Type": "application/json"}
    if token != "-":
        h["Authorization"] = "Bearer " + (token or ADM)
    req = urllib.request.Request(B + path, data=json.dumps(payload).encode() if payload is not None else None,
                                 method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=60)
        s, b = r.status, r.read()
    except urllib.error.HTTPError as e:
        s, b = e.code, e.read()
    try:
        return s, json.loads(b) if b else None
    except ValueError:
        return s, b


s, b = j("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW}, token="-")
ADM = b.get("access_token") if s == 200 and isinstance(b, dict) else None
if not ADM:
    sys.exit("Connexion admin impossible")

OUTIL = {"source": "zzjd", "droits": ["assets_lecture"], "portee_globale": True}
ASSISTANT = {**OUTIL, "usage": "assistant", "roles_delegants": ["informatique"], "mode_strict": True}


def creer(nom, jours, modele=OUTIL):
    return j("POST", "/integrations/tokens", {"nom": f"{MARQUEUR} {nom}", "jours": jours, **modele})


def expire_le(token_id):
    with Session(engine) as session:
        return session.get(ApiToken, token_id).expire_le


def verifier_garde(libelle, token_id):
    """La garde du modele refuse creation + 366 jours, comptes sur le jour de l'organisation (celui de la garde)."""
    avant = expire_le(token_id)
    with Session(engine) as session:
        jeton = session.get(ApiToken, token_id)
        jeton.expire_le = jour_local(jeton.cree_le) + timedelta(days=DUREE_MAX_JOURS + 1)
        try:
            session.commit()
            show(f"{libelle} : modification au-dela de creation + 365 jours refusee", False, "acceptee")
        except EcheanceInterdite:
            session.rollback()
            show(f"{libelle} : modification au-dela de creation + 365 jours refusee", True)
    show(f"{libelle} : echeance inchangee en base", expire_le(token_id) == avant, expire_le(token_id))


print("== Creation : 365 jours au plus, outil et assistant ==")
aujourdhui = jour_local()   # jour de Paris : l'API calcule l'echeance sur le jour de l'organisation, pas sur le jour UTC
crees = {}
for libelle, modele in (("outil", OUTIL), ("assistant", ASSISTANT)):
    s, r = creer(f"{libelle} 366", 366, modele)
    corps = json.dumps(r, ensure_ascii=False)
    show(f"{libelle} : 366 jours refuse (422)", s == 422, s)
    show(f"{libelle} : refus neutre (message fixe, sans la valeur recue)",
         r == {"detail": DUREE_HORS_BORNES, "code": "jeton_duree_hors_bornes"} and "366" not in corps, corps)
    s, r = creer(f"{libelle} 365", 365, modele)
    show(f"{libelle} : 365 jours accepte (201)", s == 201, s)
    if s == 201:
        crees[libelle] = r
        show(f"{libelle} : echeance = aujourd'hui + 365 jours", r["expire_le"] == str(aujourdhui + timedelta(days=365)),
             r["expire_le"])
for jours in (0, 730, 100000):
    s, r = creer(f"refus {jours}", jours)
    show(f"{jours} jours refuse (422 neutre)",
         s == 422 and r == {"detail": DUREE_HORS_BORNES, "code": "jeton_duree_hors_bornes"}, s)
s, r = creer("defaut", None)
show("valeur absente (null) refusee", s == 422, s)
s, r = j("POST", "/integrations/tokens", {"nom": f"{MARQUEUR} sans duree", **OUTIL})
show("sans duree : 90 jours par defaut", s == 201 and r["expire_le"] == str(aujourdhui + timedelta(days=90)), s)
with Session(engine) as session:
    refuses = session.exec(select(ApiToken).where(ApiToken.nom.like(f"{MARQUEUR} %366"))).all()
show("aucun jeton enregistre pour les refus", refuses == [], len(refuses))

print("== Modification : aucune route ne prolonge un jeton ==")
outil = crees.get("outil")
if outil:
    avant = expire_le(outil["id"])
    loin = str(aujourdhui + timedelta(days=800))
    for chemin, corps in ((f"/integrations/tokens/{outil['id']}/mode", {"mode_strict": False, "expire_le": loin}),
                          (f"/integrations/tokens/{outil['id']}/mode", {"mode_strict": False, "jours": 800}),
                          (f"/integrations/tokens/{outil['id']}/usage",
                           {"usage": "assistant", "roles_delegants": ["informatique"], "jours": 800})):
        s, r = j("PUT", chemin, corps)
        show(f"PUT {chemin.rsplit('/', 1)[1]} avec une echeance refuse (422)", s == 422, s)
    show("echeance inchangee apres les refus", expire_le(outil["id"]) == avant, expire_le(outil["id"]))
    s, r = j("PUT", f"/integrations/tokens/{outil['id']}/mode", {"mode_strict": False})
    show("changement de mode sans echeance : accepte, echeance inchangee", s == 200 and expire_le(outil["id"]) == avant, s)

    print("== Garde du modele (toute route, PostgreSQL) ==")
    verifier_garde("jeton cree maintenant", outil["id"])
    # Horloge fixee a 23h30 UTC (deja le lendemain a Paris) : le jour UTC et le jour de l'organisation different.
    for saison, cree_le in (("ete", datetime(2026, 6, 15, 23, 30)), ("hiver", datetime(2026, 1, 15, 23, 30))):
        with Session(engine) as session:
            fixe = ApiToken(nom=f"{MARQUEUR} garde 23h30 {saison}", token_hash=f"zzjd-garde-{saison}-" + "0" * 40, prefixe="kik_zzjd",
                            source="zzjd", droits="assets_lecture", cree_le=cree_le,
                            expire_le=jour_local(cree_le) + timedelta(days=DUREE_MAX_JOURS))
            session.add(fixe)
            session.commit()
            fixe_id = fixe.id
        show(f"23h30 UTC ({saison}) : 365 jours a partir du jour de Paris accepte a la creation", fixe_id is not None, fixe_id)
        verifier_garde(f"jeton cree a 23h30 UTC ({saison})", fixe_id)

    print("== Un porteur de jeton /v1 ne cree ni ne modifie de jeton ==")
    for methode, chemin, corps in (("POST", "/integrations/tokens", {"nom": f"{MARQUEUR} par jeton", "jours": 366, **OUTIL}),
                                   ("PUT", f"/integrations/tokens/{outil['id']}/mode", {"mode_strict": True})):
        s, r = j(methode, chemin, corps, token=outil["jeton"])
        show(f"{methode} {chemin.split('/')[2]} avec un jeton d'API refuse", s in (401, 403), s)

print("== Migration 0037 : jetons existants ==")
spec = importlib.util.spec_from_file_location("m0037", "/app/migrations/versions/0037_api_token_duree_max.py")
m0037 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m0037)
maintenant = datetime.now(timezone.utc).replace(tzinfo=None)
jour = maintenant.date()
CAS = {
    # nom : (creation, echeance actuelle, echeance attendue apres migration)
    "ancien": (maintenant - timedelta(days=400), jour + timedelta(days=330), jour + timedelta(days=30)),
    "recent": (maintenant - timedelta(days=10), (maintenant - timedelta(days=10)).date() + timedelta(days=730),
               (maintenant - timedelta(days=10)).date() + timedelta(days=365)),
    "expire": (maintenant - timedelta(days=800), (maintenant - timedelta(days=70)).date(), (maintenant - timedelta(days=70)).date()),
    "proche du terme": (maintenant - timedelta(days=380), jour + timedelta(days=10), jour + timedelta(days=10)),
    "sous la borne": (maintenant - timedelta(days=5), jour + timedelta(days=300), jour + timedelta(days=300)),
}
ids = {}
with engine.begin() as cx:
    for i, (nom, (cree, echeance, _)) in enumerate(CAS.items()):
        ids[nom] = cx.execute(text(
            "INSERT INTO api_tokens (nom, token_hash, prefixe, source, droits, portee_globale, mode_strict, confirmation_requise, "
            "expire_le, actif, cree_le, utilisations) VALUES (:n, :h, 'kik_zzjd', 'zzjd', 'assets_lecture', true, true, false, "
            ":e, true, :c, 0) RETURNING id"), {"n": f"{MARQUEUR} migration {nom}", "h": f"zzjd-migration-{i}-" + "0" * 40,
                                                "e": echeance, "c": cree}).scalar_one()
with engine.begin() as cx:
    modifies = m0037.raccourcir(cx, maintenant)
nos_ids = set(ids.values())
touches = [ligne for ligne in modifies if ligne[0] in nos_ids]
print(f"INFO jetons touches par la migration : {len(modifies)} (dont {len(touches)} jetons de test ZZJD)")
for nom, (_, _, attendue) in CAS.items():
    show(f"migration : jeton {nom} -> {attendue}", expire_le(ids[nom]) == attendue, expire_le(ids[nom]))
show("migration : seuls les jetons ancien et recent sont modifies",
     sorted(ligne[0] for ligne in touches) == sorted([ids["ancien"], ids["recent"]]), touches)
with Session(engine) as session:
    traces = session.exec(select(AuditLog).where(AuditLog.action == ACTION, AuditLog.target.in_([str(i) for i in nos_ids]))).all()
show("migration : une trace par jeton modifie", sorted(t.target for t in traces) == sorted([str(ids["ancien"]), str(ids["recent"])]),
     [t.target for t in traces])
show("migration : traces techniques seulement (systeme, identifiant, dates ; ni nom, ni createur, ni adresse)",
     all(t.actor == "systeme" and MARQUEUR not in (t.detail or "") and t.ip is None and t.detail.startswith("migration 0037")
         for t in traces), [t.detail for t in traces])
with engine.begin() as cx:
    show("migration : un second passage ne modifie plus rien",
         [ligne for ligne in m0037.raccourcir(cx, maintenant) if ligne[0] in nos_ids] == [])
with Session(engine) as session:
    jeton = session.get(ApiToken, ids["ancien"])
    jeton.actif = False
    session.commit()
show("jeton en delai de grace : revocation possible", expire_le(ids["ancien"]) == jour + timedelta(days=30))

print("== Nettoyage ==")
with engine.begin() as cx:
    cx.execute(text("DELETE FROM audit_log WHERE action = :a AND target IN (SELECT CAST(id AS TEXT) FROM api_tokens WHERE nom LIKE :m)"),
               {"a": ACTION, "m": MARQUEUR + " %"})
    cx.execute(text("DELETE FROM api_token_scopes WHERE token_id IN (SELECT id FROM api_tokens WHERE nom LIKE :m)"), {"m": MARQUEUR + " %"})
    cx.execute(text("DELETE FROM api_tokens WHERE nom LIKE :m"), {"m": MARQUEUR + " %"})
with Session(engine) as session:
    show("nettoyage : aucun jeton ZZJD restant", session.exec(select(ApiToken).where(ApiToken.nom.like(MARQUEUR + " %"))).all() == [])

print(f"ECHECS: {fails}")
sys.exit(1 if fails else 0)
