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

"""Correctifs par appareil proposes par un assistant, sous carte (#756), sur PostgreSQL reel : droits, portee, carte, journal
occupe, double clic, situation changee, securite, anonymisation, jetons outil intacts. Donnees fictives ZZCB* uniquement,
nettoyees en fin d'execution. ASCII strict.
"""
import contextlib
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta

sys.path.insert(0, "/app")

from sqlmodel import Session, func, select, text  # noqa: E402

from app import confirmations, tickets as svc  # noqa: E402
from app.audit_attente import PASSAGE_DIRECT_SEC  # noqa: E402
from app.audit_chaine import VERROU_CHAINE  # noqa: E402
from app.auth import hash_password  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import (Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, Asset, AuditAttente, AuditLog,  # noqa: E402
                        Confirmation, Entite, Ticket, TicketComment, TicketCorrectif, TicketCorrectifAppareil,
                        TicketSecurityDetail, User)

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
ASSISTANT = ["correctifs_appareils_ecriture"]
AJOUT = "ticket_correctif_appareils_ajout.ajouter"
MAJ = "ticket_correctif_appareil_maj.modifier"
fails = 0
tickets_crees = []


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:400] if detail and not ok else ""))


def call(method, path, payload=None, cookie=None, bearer=None, delegation=None):
    h = {"Content-Type": "application/json"}
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    if cookie:
        h.update({"Cookie": "kikan_session=" + cookie, "X-Kikan-Request": "1"})
    if delegation:
        h["X-Kikan-Delegation"] = delegation
    req = urllib.request.Request(B + path, data=json.dumps(payload).encode() if payload is not None else None,
                                 method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            status, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read()
    try:
        return status, json.loads(body) if body else None
    except ValueError:
        return status, body


def login(user, pw):
    s, b = call("POST", "/auth/login", {"username": user, "password": pw})
    assert s == 200, (user, s)
    return b["access_token"]


def jeton(adm, nom, droits, *, assistant=True, entites=None, roles=("informatique",)):
    corps = {"nom": nom, "source": nom.lower().replace("_", "-"), "droits": droits, "duree_jours": 30, "mode_strict": True,
             "usage": "assistant" if assistant else "outil", "portee_globale": entites is None}
    if assistant:
        corps["roles_delegants"] = list(roles)
    if entites is not None:
        corps["entites"] = entites
    s, b = call("POST", "/integrations/tokens", corps, cookie=adm)
    assert s == 201, (nom, s, b)
    return b["id"], b["jeton"]


def assistant(cookie, adm, nom, droits, **options):
    ident, bearer = jeton(adm, nom, droits, **options)
    s, b = call("POST", "/delegations", {"token_id": ident}, cookie=cookie)
    assert s == 201, (nom, s, b)
    return {"bearer": bearer, "delegation": b["delegation"]}


def carte_de(cookie, conf_id):
    return call("GET", "/confirmations/" + conf_id, cookie=cookie)


def cliquer(cookie, conf_id, empreinte=None):
    if empreinte is None:
        empreinte = carte_de(cookie, conf_id)[1]["empreinte"]
    return call("POST", f"/confirmations/{conf_id}/valider", {"empreinte": empreinte}, cookie=cookie)


def lignes(carte):
    return {l["champ"]: l["valeur"] for l in carte["recapitulatif"] or []}


def attendre_file():
    fin = time.monotonic() + 20
    while time.monotonic() < fin:
        with Session(engine) as s:
            if s.exec(select(AuditAttente.id)).first() is None:
                return
        time.sleep(0.3)


def audits(cible, depuis):
    attendre_file()
    with Session(engine) as s:
        return [(a.action, a.actor, a.confirme_par, a.detail or "") for a in s.exec(
            select(AuditLog).where(AuditLog.target == cible, AuditLog.id > depuis).order_by(AuditLog.id)).all()]


def dernier_audit():
    attendre_file()
    with Session(engine) as s:
        return s.exec(select(func.max(AuditLog.id))).one() or 0


def carte_en_base(conf_id):
    with Session(engine) as s:
        c = s.get(Confirmation, conf_id)
        return c.statut, c.contenu


def vide_et(conf_id, statut):
    return carte_en_base(conf_id) == (statut, None)


@contextlib.contextmanager
def journal_bloque():
    with engine.connect() as verrou:
        verrou.execute(text("SELECT pg_advisory_lock(:c)"), {"c": VERROU_CHAINE})
        try:
            yield
        finally:
            verrou.execute(text("SELECT pg_advisory_unlock(:c)"), {"c": VERROU_CHAINE})


def en_parallele(*appels):
    sorties = [None] * len(appels)

    def lancer(i):
        sorties[i] = appels[i]()

    fils = [threading.Thread(target=lancer, args=(i,)) for i in range(len(appels))]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    return sorties


def lignes_bdd(ticket_id):
    with Session(engine) as s:
        return [x.model_dump() for x in s.exec(select(TicketCorrectifAppareil).where(
            TicketCorrectifAppareil.ticket_id == ticket_id).order_by(TicketCorrectifAppareil.id)).all()]


def carte_de_tous(conf_id, cookie):
    s, c = carte_de(cookie, conf_id)
    assert s == 200, (s, c)
    return c, lignes(c)


def attendre_blocage(pid_bloquant):
    """Attend qu'une requete soit arretee sur un verrou."""
    requete = text("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' "
                   "AND datname = current_database() AND :pid_bloquant = ANY(pg_blocking_pids(pid))")
    for _ in range(100):
        with engine.connect() as c:
            if c.execute(requete, {"pid_bloquant": pid_bloquant}).scalar():
                return True
        time.sleep(0.05)
    return False


def rang_suivant_libre(tenu, suivant, clic):
    """Le verrou `tenu` est pris, le clic s'arrete dessus : la ligne `suivant`, de rang superieur, doit rester libre."""
    sortie = []
    fil = threading.Thread(target=lambda: sortie.append(clic()[0]))
    with engine.connect() as c:
        tenue = c.begin()
        c.execute(text(tenu[0]), tenu[1])
        pid_bloquant = c.execute(text("SELECT pg_backend_pid()")).scalar()
        fil.start()
        bloque = attendre_blocage(pid_bloquant)
        try:
            c.execute(text(suivant[0] + " FOR UPDATE NOWAIT"), suivant[1])
            libre = True
        except Exception:  # noqa: BLE001  (55P03 : le clic tient deja ce rang)
            libre = False
        tenue.rollback()
    fil.join()
    return bloque, libre, sortie


def cleanup():
    with Session(engine) as s:
        toks = [t.id for t in s.exec(select(ApiToken).where(ApiToken.nom.like("ZZCB%"))).all()]
        for modele in (Confirmation, ApiDelegation, ApiTokenScope):
            for x in s.exec(select(modele).where(modele.token_id.in_(toks))).all():
                s.delete(x)
            s.flush()
        for t in s.exec(select(ApiToken).where(ApiToken.id.in_(toks))).all():
            s.delete(t)
        ids = set(s.exec(select(Ticket.id).where(Ticket.titre.like("ZZCB%"))).all()) | set(tickets_crees)
        for tid in ids:
            for modele in (TicketComment, TicketCorrectifAppareil, TicketCorrectif, TicketSecurityDetail):
                for x in s.exec(select(modele).where(modele.ticket_id == tid)).all():
                    s.delete(x)
            s.flush()
            t = s.get(Ticket, tid)
            if t:
                s.delete(t)
        s.flush()
        for x in s.exec(select(Asset).where(Asset.identifiant_interne.like("ZZCB-%"))).all():
            s.delete(x)
        for a in s.exec(select(Account).where(Account.username.like("zzcb_%"))).all():
            for x in s.exec(select(AccountScope).where(AccountScope.account_id == a.id)).all():
                s.delete(x)
            s.flush()
            s.delete(a)
        s.flush()
        for u in s.exec(select(User).where(User.matricule.like("ZZ-TEST-CB%"))).all():
            s.delete(u)
        s.flush()
        for e in s.exec(select(Entite).where(Entite.code.like("ZZCB%"))).all():
            s.delete(e)
        s.commit()


def main():
    adm = login(ADMIN, ADMIN_PW)
    ents = {}
    for c in "AB":
        s, e = call("POST", "/entites", {"nom": f"ZZCB Entite {c}", "code": f"ZZCB{c}"}, cookie=adm)
        assert s == 201, (s, e)
        ents[c] = e["id"]
    s, u = call("POST", "/users", {"matricule": "ZZ-TEST-CB1", "nom": "ZZCBSAL", "prenom": "Camille",
                                   "email": "zzcb.1@exemple.test", "entite_id": ents["A"]}, cookie=adm)
    assert s == 201, (s, u)
    salarie = u["id"]

    def actif(nom, entite="A"):
        with Session(engine) as s:
            a = Asset(identifiant_interne="ZZCB-" + nom, numero_serie="ZZCBSN-" + nom, type="ZZCB poste", marque="ZZCBMARQUE",
                      modele="M1", entite_id=ents[entite])
            s.add(a)
            s.commit()
            return a.id

    with Session(engine) as s:
        for nom, role, globale in (("it", "informatique", True), ("tech", "informatique", True), ("rh", "rh", True),
                                   ("lec", "lecture", True)):
            s.add(Account(username="zzcb_" + nom, nom_affiche="ZZCB " + nom.upper(), hashed_password=hash_password(PW),
                          role=role, actif=True, portee_globale=globale))
        s.commit()
        comptes = {n: s.exec(select(Account.id).where(Account.username == "zzcb_" + n)).one() for n in
                   ("it", "tech", "rh", "lec")}
        admin_id = s.exec(select(Account.id).where(Account.username == ADMIN)).one()
    autre_it, tech, rh, lec = (login("zzcb_" + n, PW) for n in ("it", "tech", "rh", "lec"))

    def ouvrir(titre, entite="A"):
        corps = {"nature_code": "correctif_securite", "titre": "ZZCB " + titre, "description": "ZZCB"}
        if entite == "A":
            corps["user_id"] = salarie
        else:
            corps["entite_id"] = ents[entite]
        s, t = call("POST", "/tickets", corps, cookie=adm)
        assert s == 201, (s, t)
        tickets_crees.append(t["id"])
        return t["id"], t["reference"]

    def poser(tid, *ids, **extra):
        s, r = call("POST", f"/tickets/{tid}/correctif/appareils", {"asset_ids": list(ids), **extra}, cookie=adm)
        assert s == 200, (s, r)
        return [x["id"] for x in lignes_bdd(tid)]

    def ecran(tid, ligne, cookie=None, **corps):
        s, r = call("PUT", f"/tickets/{tid}/correctif/appareils/{ligne}", corps, cookie=cookie or adm)
        assert s == 200, (s, r)

    ia = assistant(adm, adm, "ZZCB_ASS", ASSISTANT)
    ia_b = assistant(adm, adm, "ZZCB_ASSB", ASSISTANT, entites=[ents["A"]])   # limite a l'entite A
    p1, p2, p3, p4 = (actif(f"PC-{n}") for n in (1, 2, 3, 4))
    hors = actif("HORS", "B")

    def ajout(ref, qui=None, suffixe="?dry_run=true", **corps):
        return call("POST", f"/v1/tickets/{ref}/correctif/appareils{suffixe}", corps, **(qui or ia))

    def maj(ref, ligne, qui=None, suffixe="?dry_run=true", **corps):
        return call("PUT", f"/v1/tickets/{ref}/correctif/appareils/{ligne}{suffixe}", corps, **(qui or ia))

    def proposer(reponse):
        s, b = reponse
        assert s == 202 and b.get("confirmation"), (s, b)
        return b["confirmation"]["id"]

    def en_attente():
        with Session(engine) as s:
            return s.exec(select(func.count()).select_from(Confirmation).where(
                Confirmation.statut == "en_attente", Confirmation.operation.like("ticket_correctif_appareil%"))).one()

    print("== 1. Ajout en lot nominal ==")
    tid, ref = ouvrir("ajout")
    depuis = dernier_audit()
    s, b = ajout(ref, identifiants="ZZCB-PC-1\nzzcbsn-PC-2", asset_ids=[p3], libelle="ZZCB serveur libre")
    show("simulation : 202, une carte, rien d'ecrit", s == 202 and b["simulation"] is True and b["resultat"] == "modifie"
         and b["confirmation"]["operation"] == AJOUT and not lignes_bdd(tid)
         and set(b) == {"simulation", "resultat", "reference", "confirmation"}, (s, b))
    show("reponse a l'assistant : ni titre, ni materiel, ni nombre", "ZZCB ajout" not in str(b) and "ZZCB-PC" not in str(b)
         and "ZZCBMARQUE" not in str(b) and "ajouts" not in str(b), b)
    cid = b["confirmation"]["id"]
    carte, vu = carte_de_tous(cid, adm)
    show("carte : ticket, compteurs, apercu, restants, echeance", vu["ticket"] == "ZZCB ajout" and vu["ajouts"] == "4"
         and vu["deja_presents"] == "0" and vu["restants"] == "0 -> 4" and vu["echeance"].startswith("inchang")
         and vu["libelle"] == "ZZCB serveur libre" and vu["pilote"] == "non"
         and f"#{p1}" in vu["appareils.0"] and "ZZCB-PC-1" in vu["appareils.0"] and "ZZCBA" in vu["appareils.0"], vu)
    with Session(engine) as s:
        conf = s.get(Confirmation, cid)
        cible, contenu = conf.cible, conf.contenu
    show("cible et contenu : ni identifiant ni nom de materiel dans la cible", cible.startswith(f"tickets/{ref}/correctif/appareils/ajout/")
         and "ZZCB" not in cible and contenu["asset_ids"] == sorted([p1, p2, p3]), (cible, contenu))
    s, b = cliquer(adm, cid)
    crees = lignes_bdd(tid)
    show("clic : 4 lignes creees", s == 200 and len(crees) == 4 and b["reference"] == str(tid), (s, b, crees))
    traces = audits(ref, depuis)
    show("audit : trace lignes=, sans materiel, confirmee par la personne",
         any(t[0] == "ticket_correctif_appareils_ajout" and t[3].startswith("lignes=") and t[2] == ADMIN for t in traces)
         and any(t[0] == "api_ticket_correctif_appareils_ajout" and t[1] == "api:ZZCB_ASS" and t[2] == ADMIN for t in traces)
         and not any("ZZCB-" in t[3] or "ZZCBMARQUE" in t[3] for t in traces), traces)

    print("== 1bis. Deja presents et plafond ==")
    avant = en_attente()
    s, b = ajout(ref, asset_ids=[p1, p2], libelle="ZZCB serveur libre")
    show("rien a ajouter : inchange, aucune carte", s == 202 and b["resultat"] == "inchange" and b["confirmation"] is None
         and en_attente() == avant, (s, b))
    s, b = ajout(ref, asset_ids=[p1, p4])
    carte, vu = carte_de_tous(b["confirmation"]["id"], adm)
    show("un nouveau et un deja present", vu["ajouts"] == "1" and vu["deja_presents"] == "1" and vu["restants"] == "4 -> 5", vu)
    s, b = ajout(ref, asset_ids=list(range(1, 502)))
    show("plus de 500 : 422", s == 422, (s, b))

    print("== 3. Droits et refus ==")
    avant = en_attente()
    mixte = assistant(adm, adm, "ZZCB_MIX", ["correctifs_ecriture", "correctifs_lecture"])
    ligne = lignes_bdd(tid)[0]["id"]
    refus = {
        "correctifs_ecriture seul (ajout)": ajout(ref, qui=mixte, asset_ids=[p4]),
        "correctifs_ecriture seul (ligne)": maj(ref, ligne, qui=mixte, pilote=True),
        "sans dry_run": ajout(ref, suffixe="", asset_ids=[p4]),
        "sans dry_run (ligne)": maj(ref, ligne, suffixe="", pilote=True),
        "DELETE": call("DELETE", f"/v1/tickets/{ref}/correctif/appareils/{ligne}?dry_run=true", **ia),
        "deploiement": call("POST", f"/v1/tickets/{ref}/correctif/deploiement?dry_run=true", {
            "date_deploiement": str(date.today()), "outil": "z", "corriges_attendus": 0}, **ia),
        "actualisation": call("POST", f"/v1/tickets/{ref}/correctif/actualisation?dry_run=true", {}, **ia),
        "apercu": call("POST", "/v1/correctifs/apercu?dry_run=true", {"reference": "CERTFR-2026-AVI-0001"}, **ia),
        "PUT correctifs": call("PUT", "/v1/correctifs/zzcb-1?dry_run=true", {"reference": "CERTFR-2026-AVI-0001"}, **ia),
    }
    for nom, (s, b) in refus.items():
        show("403 : " + nom, s == 403, (s, b))
    for role, ck in (("rh", rh), ("lecture", lec)):
        ident, bearer = jeton(adm, "ZZCB_" + role.upper(), ASSISTANT, roles=("informatique",))
        s, b = call("POST", "/delegations", {"token_id": ident}, cookie=ck)
        show("role " + role + " : pas de delegation", s in (403, 404), (s, b))
    s, b = maj(ref, ligne, etat="a_la_main", technicien_id=comptes["tech"])
    show("technicien tiers : 403", s == 403, (s, b))
    s, b = maj(ref, ligne, qui=mixte, etat="a_la_main", technicien_id=comptes["tech"])
    show("technicien tiers sans le droit : refus du droit d'abord", s == 403 and b["detail"] == "Droit insuffisant pour ce jeton", (s, b))
    show("aucune carte apres les refus", en_attente() == avant)
    for niveau in ("signale", "incident"):
        sec_id, sec_ref = ouvrir("securite " + niveau)
        ls = poser(sec_id, p1)
        with Session(engine) as s:
            t = s.get(Ticket, sec_id)
            t.niveau_securite = niveau
            s.add(t)
            s.commit()
        s1, b1 = ajout(sec_ref, asset_ids=[p2])
        s2, b2 = maj(sec_ref, ls[0], pilote=True)
        show(f"ticket {niveau} : 403", s1 == 403 and s2 == 403, (s1, b1, s2, b2))

    print("== 4. Portee ==")
    avant = en_attente()
    textes = []
    for nom, corps in (("asset_id hors portee", {"asset_ids": [hors]}), ("asset_id inexistant", {"asset_ids": [99999999]}),
                       ("identifiant hors portee", {"identifiants": "ZZCB-HORS"}),
                       ("identifiant inexistant", {"identifiants": "ZZCB-NEANT"})):
        s, b = ajout(ref, qui=ia_b, **corps)
        textes.append(b.get("detail") if isinstance(b, dict) else b)
        show("404 sans echo : " + nom, s == 404 and "ZZCB-" not in str(b) and str(hors) not in str(b), (s, b))
    show("404 uniforme", len(set(textes)) == 1, textes)
    tb, rb = ouvrir("entite B", "B")
    s, b = ajout(rb, qui=ia_b, asset_ids=[p1])
    show("ticket hors entite : 404", s == 404, (s, b))
    s, b = ajout("TKT-0000-ZZZZZZ", asset_ids=[p1])
    show("ticket inexistant : 404", s == 404, (s, b))
    mix_id, mix_ref = ouvrir("portee melee")
    lm = poser(mix_id, p1, hors)
    s, b = maj(mix_ref, lm[1], qui=ia_b, pilote=True)
    show("ligne d'un materiel hors portee : 404", s == 404, (s, b))
    s, b = maj(mix_ref, 99999999, pilote=True)
    show("ligne inexistante : 404", s == 404, (s, b))
    show("aucune carte apres les 404", en_attente() == avant)

    print("== 4 bis. Actualisation de l'avis par un assistant : refus, sans appel sortant ==")
    avant = en_attente()
    mixte_a = assistant(adm, adm, "ZZCB_MIXA", ["correctifs_ecriture", "correctifs_lecture"], entites=[ents["A"]])

    def actualiser(reference, qui=mixte, suffixe="?dry_run=true", **corps):
        return call("POST", f"/v1/tickets/{reference}/correctif/actualisation{suffixe}", corps, **qui)

    s, b = actualiser(ref, suffixe="")
    show("avis : assistant sans dry_run : 403", s == 403, (s, b))
    s, b = actualiser(ref, appliquer=True, empreinte="0" * 64)
    show("avis : assistant avec appliquer : 403", s == 403, (s, b))
    s, b = actualiser(ref, url="https://exemple.test/avis")
    show("avis : adresse dans le corps : 422", s == 422, (s, b))
    hors_entite, neant = actualiser(rb, qui=mixte_a), actualiser("TKT-0000-ZZZZZZ", qui=mixte_a)
    show("avis : ticket hors entite : 404 identique a un ticket inexistant",
         hors_entite[0] == 404 and hors_entite == neant, (hors_entite, neant))
    s, b = actualiser(sec_ref)
    show("avis : ticket de securite : 403", s == 403, (s, b))
    s, b = actualiser(ref)
    show("avis : ticket sans reference CERT-FR : 409", s == 409, (s, b))
    show("avis : aucune carte apres les refus", en_attente() == avant)
    cid = proposer(maj(mix_ref, lm[0], etat="corrige"))
    s, b = carte_de(autre_it, cid)
    s2, b2 = cliquer(autre_it, cid, "0" * 64)
    show("autre compte IT : 404 sur la carte et au clic", s == 404 and s2 == 404, (s, b, s2, b2))

    print("== Decision 3 : restants dans le perimetre ==")
    s, b = maj(mix_ref, lm[0], qui=ia_b, etat="corrige")
    carte, vu = carte_de_tous(proposer((s, b)), adm)
    show("compte limite : nombre visible seul, pas de 'resolution possible'", vu["restants"] == "1 -> 0"
         and vu["resolution"] == "Des appareils restent \u00e0 traiter : le ticket ne peut pas \u00eatre r\u00e9solu", vu)
    carte, vu = carte_de_tous(proposer(maj(mix_ref, lm[0], etat="corrige")), adm)
    show("compte global : deux restants, aucune phrase", vu["restants"] == "2 -> 1" and "resolution" not in vu, vu)

    print("== 2. Ligne : deblocage de la resolution ==")
    tid, ref = ouvrir("resolution")
    l1 = poser(tid, p1)[0]
    s, r = call("POST", f"/tickets/{tid}/statut", {"statut": "en_cours"}, cookie=adm)
    assert s == 200, (s, r)
    ecran(tid, l1, etat="en_echec", cause="poste_eteint", action="ZZCB essai")
    depuis = dernier_audit()
    s, b = maj(ref, l1, etat="corrige")
    show("corrige sans cause apres un echec : 422 comme a l'ecran", s == 422, (s, b))
    s, b = maj(ref, l1, etat="corrige", cause="autre", action="ZZCB redemarrage\nZZCB ligne 2")
    show("action d'assistant : texte complet garde les sauts de ligne", s == 202 and "ZZCB ligne 2" in str(b["confirmation"]), (s, b))
    cid = b["confirmation"]["id"]
    carte, vu = carte_de_tous(cid, adm)
    show("carte : avant -> apres, technicien, delais, restants, resolution", vu["etat_avant"] == "en_echec"
         and vu["etat"] == "corrige" and vu["cause"] == "autre" and vu["antecedent"] == "en_echec"
         and vu["action"] == "ZZCB redemarrage\nZZCB ligne 2" and vu["dans_delais"] == "oui" and vu["restants"] == "1 -> 0"
         and vu["technicien"] and vu["ligne_id"] == str(l1) and "ZZCB-PC-1" in vu["appareil"]
         and vu["resolution"].startswith("La r\u00e9solution du ticket devient possible"), vu)
    with Session(engine) as s:
        cible = s.get(Confirmation, cid).cible
    show("cible de la ligne", cible == f"tickets/{ref}/correctif/appareils/{l1}", cible)
    s, b = cliquer(adm, cid)
    ligne = lignes_bdd(tid)[0]
    with Session(engine) as s2:
        statut_ticket = s2.get(Ticket, tid).statut
    show("clic : ligne soldee, ticket reste en_cours, technicien = validateur", s == 200 and ligne["etat"] == "corrige"
         and ligne["technicien_account_id"] == admin_id and statut_ticket == "en_cours", (s, b, ligne))
    s, b = cliquer(adm, cid, "0" * 64)
    show("double clic : 409", s == 409, (s, b))
    traces = audits(ref, depuis)
    show("audit ligne : sans materiel ni texte", any(t[0] == "ticket_correctif_appareil_resultat" for t in traces)
         and not any("ZZCB" in t[3] and "ZZCB_" not in t[3] for t in traces), traces)
    s, b = maj(ref, l1, etat="corrige")
    show("meme etat sans saisie : inchange, aucune carte", s == 202 and b["resultat"] == "inchange" and b["confirmation"] is None, (s, b))
    s, r = call("POST", f"/tickets/{tid}/statut", {"statut": "resolu"}, cookie=adm)
    assert s == 200, (s, r)
    s, b = maj(ref, l1, etat="a_faire")
    show("ticket resolu, rouvrir un appareil : 409 a la simulation", s == 409, (s, b))

    print("== Technicien sur une correction ==")
    tid, ref = ouvrir("correction")
    l1 = poser(tid, p1)[0]
    ecran(tid, l1, cookie=tech, etat="corrige")
    cid = proposer(maj(ref, l1, etat="corrige", action="ZZCB precision"))
    show("carte : technicien = personne qui valide", carte_de_tous(cid, adm)[1]["technicien"] != "ZZCB TECH", carte_de_tous(cid, adm)[1])
    s, b = cliquer(adm, cid)
    show("clic : technicien = validateur", s == 200 and lignes_bdd(tid)[0]["technicien_account_id"] == admin_id, (s, b))

    print("== Decision 4 : liberation d'un appareil ==")
    tid, ref = ouvrir("liberation")
    l1 = poser(tid, p1)[0]
    ecran(tid, l1, cookie=tech, etat="en_echec", cause="poste_eteint")
    ecran(tid, l1, cookie=tech, etat="a_la_main")
    cid = proposer(maj(ref, l1, etat="a_faire"))
    vu = carte_de_tous(cid, adm)[1]
    show("carte : liberation dite, avec le nom", "ZZCB TECH" in vu["liberation"], vu)
    s, b = cliquer(adm, cid)
    show("clic : libere", s == 200 and lignes_bdd(tid)[0]["technicien_account_id"] is None
         and lignes_bdd(tid)[0]["etat"] == "a_faire", (s, b))

    print("== 5. Situation changee entre carte et clic ==")

    def perime(titre, changer, sur_ligne, attendu=409):
        tid, ref = ouvrir(titre)
        a = actif(titre.replace(" ", "-"))
        b_ = actif(titre.replace(" ", "-") + "-2")
        ligne = poser(tid, a)[0]
        cid = proposer(maj(ref, ligne, pilote=True) if sur_ligne else ajout(ref, asset_ids=[b_]))
        empreinte = carte_de(adm, cid)[1]["empreinte"]
        changer(tid, ligne, b_)
        avant = lignes_bdd(tid)
        s, r = cliquer(adm, cid, empreinte)
        show(f"{titre} : {attendu}, carte annulee, rien d'ecrit", s == attendu and vide_et(cid, "annulee")
             and lignes_bdd(tid) == avant, (s, r, carte_en_base(cid)))

    def fiche(modele, ident, **champs):
        with Session(engine) as s:
            x = s.get(modele, ident)
            for k, v in champs.items():
                setattr(x, k, v)
            s.add(x)
            s.commit()

    perime("ticket ferme lot", lambda t, l, a: fiche(Ticket, t, statut="ferme"), False)
    perime("ticket ferme ligne", lambda t, l, a: fiche(Ticket, t, statut="ferme"), True)
    perime("ticket securite lot", lambda t, l, a: fiche(Ticket, t, niveau_securite="signale"), False)
    perime("materiel supprime", lambda t, l, a: call("DELETE", f"/assets/{a}", cookie=adm), False)
    perime("ligne modifiee", lambda t, l, a: ecran(t, l, etat="corrige"), True)
    perime("pilote modifie", lambda t, l, a: ecran(t, l, pilote=True), True)
    perime("prise par un tiers", lambda t, l, a: (ecran(t, l, cookie=tech, etat="en_echec", cause="autre"),
                                                  ecran(t, l, cookie=tech, etat="a_la_main", action="z")), True)
    perime("ligne retiree", lambda t, l, a: call("DELETE", f"/tickets/{t}/correctif/appareils/{l}", cookie=adm), True)
    perime("ajout concurrent", lambda t, l, a: poser(t, a), False)

    tid, ref = ouvrir("perimetre retire")
    la = poser(tid, p1)[0]
    pb = actif("MOBILE")
    cid = proposer(ajout(ref, qui=ia_b, asset_ids=[pb]))
    empreinte = carte_de(adm, cid)[1]["empreinte"]
    fiche(Asset, pb, entite_id=ents["B"])
    s, r = cliquer(adm, cid, empreinte)
    show("materiel sorti du perimetre : 404, rien d'ecrit", s == 404 and len(lignes_bdd(tid)) == 1 and vide_et(cid, "annulee"),
         (s, r))
    cid = proposer(maj(ref, la, qui=ia_b, pilote=True))
    empreinte = carte_de(adm, cid)[1]["empreinte"]
    fiche(Asset, p1, entite_id=ents["B"])
    s, r = cliquer(adm, cid, empreinte)
    fiche(Asset, p1, entite_id=ents["A"])
    show("ligne sortie du perimetre : 404", s == 404 and not lignes_bdd(tid)[0]["pilote"], (s, r))

    print("== Securite et anonymisation : carte videe ==")
    tid, ref = ouvrir("passage securite")
    la = poser(tid, p1)[0]
    c1 = proposer(ajout(ref, asset_ids=[p2]))
    c2 = proposer(maj(ref, la, pilote=True))
    s, r = call("POST", f"/tickets/{tid}/securite/niveau", {"niveau_securite": "signale"}, cookie=adm)
    show("passage en signale : cartes annulees", s == 200 and vide_et(c1, "annulee") and vide_et(c2, "annulee"),
         (s, r, carte_en_base(c1), carte_en_base(c2)))
    tid, ref = ouvrir("anonymisation")
    la = poser(tid, p1)[0]
    cid = proposer(maj(ref, la, pilote=True))
    fiche(Ticket, tid, statut="ferme", ferme_le=datetime(2000, 1, 1))
    with Session(engine) as s:
        svc.purger_tickets_clos(s, "zzcb", ids=[tid])
    show("anonymisation : carte videe", vide_et(cid, "annulee"), carte_en_base(cid))

    print("== 5bis. Journal occupe et double clic simultane ==")
    for sur_ligne in (False, True):
        nom = "journal " + ("ligne" if sur_ligne else "lot")
        tid, ref = ouvrir(nom)
        la = poser(tid, p1)[0]
        cid = proposer(maj(ref, la, etat="corrige") if sur_ligne else ajout(ref, asset_ids=[p2]))
        empreinte = carte_de(adm, cid)[1]["empreinte"]
        avant = lignes_bdd(tid)
        with journal_bloque():
            s, r = cliquer(adm, cid, empreinte)
        show(nom + " occupe : 503, rien d'ecrit, carte gardee", s == 503 and lignes_bdd(tid) == avant
             and carte_en_base(cid)[0] == "en_attente", (s, r))
        sorties = en_parallele(lambda: cliquer(adm, cid, empreinte)[0], lambda: cliquer(adm, cid, empreinte)[0])
        show(nom + " double clic : un 200 et un 409", sorted(sorties) == [200, 409], sorties)
    # Apres un refus, l'API passe un temps par la file : sans cette attente, la suite suivante lirait le journal trop tot.
    time.sleep(PASSAGE_DIRECT_SEC)
    attendre_file()

    print("== Ordre des verrous ==")
    tid, ref = ouvrir("verrous ligne")
    la = poser(tid, p1)[0]
    cid = proposer(maj(ref, la, pilote=True))
    empreinte = carte_de(adm, cid)[1]["empreinte"]
    bloque, libre, sortie = rang_suivant_libre(
        ("SELECT id FROM accounts WHERE id = :i FOR UPDATE", {"i": admin_id}),
        ("SELECT id FROM confirmations WHERE id = :i", {"i": cid}), lambda: cliquer(adm, cid, empreinte))
    show("ligne : compte avant la confirmation", bloque and libre and sortie == [200], (bloque, libre, sortie))
    tid, ref = ouvrir("verrous lot")
    cid = proposer(ajout(ref, asset_ids=[p4]))
    empreinte = carte_de(adm, cid)[1]["empreinte"]
    bloque, libre, sortie = rang_suivant_libre(
        ("SELECT id FROM assets WHERE id = :i FOR UPDATE", {"i": p4}),
        ("SELECT id FROM tickets WHERE id = :i", {"i": tid}), lambda: cliquer(adm, cid, empreinte))
    show("lot : materiel avant le ticket", bloque and libre and sortie == [200], (bloque, libre, sortie))

    print("== 6. Jeton outil inchange ==")
    tid, ref = ouvrir("outil")
    ident, outil = jeton(adm, "ZZCB_OUTIL", ["correctifs_ecriture", "correctifs_lecture"], assistant=False)
    s, b = call("POST", f"/v1/tickets/{ref}/correctif/appareils", {"asset_ids": [p1]}, bearer=outil)
    show("outil : ajout direct 200", s == 200 and b["ajoutes"] == 1 and len(lignes_bdd(tid)) == 1, (s, b))
    l1 = lignes_bdd(tid)[0]["id"]
    s, b = call("PUT", f"/v1/tickets/{ref}/correctif/appareils/{l1}", {"pilote": True}, bearer=outil)
    show("outil : ligne directe 200", s == 200 and lignes_bdd(tid)[0]["pilote"], (s, b))
    s, b = call("POST", f"/v1/tickets/{ref}/correctif/appareils", {"asset_ids": [99999999]}, bearer=outil)
    show("outil : materiel inconnu reste 422", s == 422, (s, b))
    s, b = call("DELETE", f"/v1/tickets/{ref}/correctif/appareils/{l1}", bearer=outil)
    show("outil : retrait 200", s == 200 and not lignes_bdd(tid), (s, b))
    s, b = call("POST", "/integrations/tokens", {"nom": "ZZCB_NON", "source": "zzcb-non", "droits": ASSISTANT,
                                                 "duree_jours": 30, "usage": "outil", "portee_globale": True}, cookie=adm)
    show("jeton outil avec le droit d'assistant : 422", s == 422, (s, b))


if __name__ == "__main__":
    cleanup()
    try:
        main()
    finally:
        cleanup()
    print(f"\n{fails} echec(s)")
    sys.exit(1 if fails else 0)
