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

"""Statut et commentaire public d'un ticket par un assistant, sous carte (#743), sur PostgreSQL reel : droits, portee, carte,
e-mail apres le clic seulement, journal occupe, double clic, situation changee, anonymisation, securite, jeton outil intact.
Donnees fictives ZZTS* uniquement, nettoyees en fin d'execution. ASCII strict.
"""
import contextlib
import json
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/app")

from sqlmodel import Session, func, select, text  # noqa: E402

from app import confirmations, tickets as svc  # noqa: E402
from app.audit_chaine import VERROU_CHAINE  # noqa: E402
from app.auth import hash_password  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import (Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, AuditAttente, AuditLog,  # noqa: E402
                        Confirmation, Entite, Setting, Ticket, TicketComment, TicketSecurityDetail, User)

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
TEXTE = "Bonjour,\nLe poste est pret.\n\nPassez le prendre jeudi. ZZTS_TEXTE"
SUIVI = ["tickets_suivi_ecriture"]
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


def etat(ticket_id):
    """(statut, niveau, commentaires [(auteur, interne, contenu)])."""
    with Session(engine) as s:
        t = s.get(Ticket, ticket_id)
        coms = s.exec(select(TicketComment).where(TicketComment.ticket_id == ticket_id).order_by(TicketComment.id)).all()
        return t.statut, t.niveau_securite, [(c.auteur_account_id, c.interne, c.contenu) for c in coms]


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


@contextlib.contextmanager
def sonde_smtp():
    """Serveur TCP local : chaque connexion est une tentative d'envoi d'e-mail."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(20)
    srv.settimeout(0.3)
    hits, stop = [], threading.Event()

    def boucle():
        while not stop.is_set():
            try:
                conn, _ = srv.accept()
            except OSError:
                continue
            hits.append(1)
            with contextlib.suppress(OSError):
                conn.sendall(b"421 zz.exemple.test indisponible\r\n")
                conn.close()

    fil = threading.Thread(target=boucle, daemon=True)
    fil.start()
    reglages = {"mail_hote": "127.0.0.1", "mail_port": str(srv.getsockname()[1]), "mail_expediteur": "kikan@exemple.test",
                "mail_securite": "aucune", "mail_actif": "1"}
    with Session(engine) as s:
        avant = {k: (s.get(Setting, k).value if s.get(Setting, k) else None) for k in reglages}
        for k, v in reglages.items():
            ligne = s.get(Setting, k) or Setting(key=k, value=v)
            ligne.value = v
            s.add(ligne)
        s.commit()
    try:
        yield hits
    finally:
        with Session(engine) as s:
            for k, v in avant.items():
                ligne = s.get(Setting, k)
                if v is None:
                    s.delete(ligne)
                else:
                    ligne.value = v
                    s.add(ligne)
            s.commit()
        stop.set()
        fil.join(timeout=2)
        srv.close()


def envois(hits, attendu, delai=5.0):
    """Nombre de tentatives d'envoi, apres avoir laisse passer les taches de fond."""
    fin = time.monotonic() + delai
    while time.monotonic() < fin and len(hits) < attendu:
        time.sleep(0.2)
    time.sleep(0.8)
    return len(hits)


def calme(hits):
    """Nombre d'envois une fois les e-mails de creation et de changement de statut partis."""
    fin = time.monotonic() + 15
    vu, depuis = len(hits), time.monotonic()
    while time.monotonic() < fin and time.monotonic() - depuis < 2:
        time.sleep(0.2)
        if len(hits) != vu:
            vu, depuis = len(hits), time.monotonic()
    svc.reset_mail_limits()   # l'anti-rafale (un e-mail par ticket toutes les 10 min) masquerait celui du clic
    return vu


def cleanup():
    with Session(engine) as s:
        toks = [t.id for t in s.exec(select(ApiToken).where(ApiToken.nom.like("ZZTS%"))).all()]
        for modele in (Confirmation, ApiDelegation, ApiTokenScope):
            for x in s.exec(select(modele).where(modele.token_id.in_(toks))).all():
                s.delete(x)
            s.flush()
        for t in s.exec(select(ApiToken).where(ApiToken.id.in_(toks))).all():
            s.delete(t)
        ids = set(s.exec(select(Ticket.id).where(Ticket.titre.like("ZZTS%"))).all()) | set(tickets_crees)
        for tid in ids:
            for modele in (TicketComment, TicketSecurityDetail):
                for x in s.exec(select(modele).where(modele.ticket_id == tid)).all():
                    s.delete(x)
            s.flush()
            t = s.get(Ticket, tid)
            if t:
                s.delete(t)
        s.flush()
        for a in s.exec(select(Account).where(Account.username.like("zzts_%"))).all():
            for x in s.exec(select(AccountScope).where(AccountScope.account_id == a.id)).all():
                s.delete(x)
            s.flush()
            s.delete(a)
        s.flush()
        for u in s.exec(select(User).where(User.matricule.like("ZZ-TEST-TS%"))).all():
            s.delete(u)
        s.flush()
        for e in s.exec(select(Entite).where(Entite.code.like("ZZTS%"))).all():
            s.delete(e)
        s.commit()


def main():
    adm = login(ADMIN, ADMIN_PW)
    ents, users = {}, {}
    for c in "AB":
        s, e = call("POST", "/entites", {"nom": f"ZZTS Entite {c}", "code": f"ZZTS{c}"}, cookie=adm)
        assert s == 201, (s, e)
        ents[c] = e["id"]

    def salarie(n, entite="A"):
        s, u = call("POST", "/users", {"matricule": f"ZZ-TEST-TS{n}", "nom": f"ZZTS{n}", "prenom": "Camille",
                                       "email": f"zzts.{n}@exemple.test", "entite_id": ents[entite]}, cookie=adm)
        assert s == 201, (s, u)
        return u["id"]

    users["A"] = salarie("a")
    with Session(engine) as s:
        for nom, role in (("it", "informatique"), ("rh", "rh"), ("lec", "lecture"), ("dem", "demandeur")):
            s.add(Account(username="zzts_" + nom, hashed_password=hash_password(PW), role=role, actif=True,
                          portee_globale=role != "demandeur", user_id=users["A"] if role == "demandeur" else None))
        s.commit()
        admin_id = s.exec(select(Account.id).where(Account.username == ADMIN)).one()
    autre_it, rh, lec, dem = (login("zzts_" + n, PW) for n in ("it", "rh", "lec", "dem"))

    def ouvrir(titre, user_id=None, statut="nouveau"):
        s, t = call("POST", "/tickets", {"nature_code": "autre", "titre": "ZZTS " + titre, "description": "ZZTS",
                                         "user_id": user_id or users["A"]}, cookie=adm)
        assert s == 201, (s, t)
        tickets_crees.append(t["id"])
        chemin = {"nouveau": (), "en_cours": ("en_cours",), "resolu": ("en_cours", "resolu")}[statut]
        for suivant in chemin:
            s, b = call("POST", f"/tickets/{t['id']}/statut", {"statut": suivant}, cookie=adm)
            assert s == 200, (s, b)
        return t["id"], t["reference"]

    ia = assistant(adm, adm, "ZZTS_ASS", SUIVI)

    def simuler_statut(ref, statut, qui=None, suffixe="?dry_run=true"):
        return call("POST", f"/v1/tickets/{ref}/statut{suffixe}", {"statut": statut}, **(qui or ia))

    def simuler_texte(ref, contenu=TEXTE, qui=None, suffixe="?dry_run=true", **extra):
        return call("POST", f"/v1/tickets/{ref}/commentaires{suffixe}", {"contenu": contenu, **extra}, **(qui or ia))

    def proposer_statut(ref, statut):
        s, b = simuler_statut(ref, statut)
        assert s == 202, (s, b)
        return b["confirmation"]["id"]

    def proposer_texte(ref, contenu=TEXTE):
        s, b = simuler_texte(ref, contenu)
        assert s == 202, (s, b)
        return b["confirmation"]["id"]

    def en_attente():
        with Session(engine) as s:
            return s.exec(select(func.count()).select_from(Confirmation).where(
                Confirmation.statut == "en_attente", Confirmation.operation.like("ticket_%"))).one()

    print("== 1. Statut : carte puis clic ==")
    tid, ref = ouvrir("nominal statut")
    depuis = dernier_audit()
    s, b = simuler_statut(ref.lower(), "en_cours")
    show("simulation : 202, carte proposee, rien d'ecrit", s == 202 and b["simulation"] is True
         and b["confirmation"]["operation"] == "ticket_statut.modifier" and etat(tid)[0] == "nouveau", (s, b))
    show("simulation : ni titre, ni salarie, ni texte ; seul le statut actuel est rendu", "ZZTS nominal" not in str(b) and "ZZ-TEST" not in str(b)
         and "ZZTSa" not in str(b) and set(b) == {"simulation", "resultat", "reference", "confirmation"}, b)
    cid = b["confirmation"]["id"]
    s, carte = carte_de(adm, cid)
    vu = lignes(carte)
    show("carte : titre, salarie, statuts, pas d'e-mail", s == 200 and vu["ticket"] == "ZZTS nominal statut"
         and vu["salarie"] == "Camille ZZTSa" and vu["reference"] == ref and vu["statut_precedent"] == "nouveau"
         and vu["statut"] == "en_cours" and vu["notification"] == "non" and "@" not in str(carte), carte)
    s, b = cliquer(adm, cid)
    show("clic : statut change", s == 200 and etat(tid)[0] == "en_cours" and b["reference"] == str(tid), (s, b))
    traces = audits(ref, depuis)
    show("audit : jeton et personne", [t[:3] for t in traces if t[0] == "api_ticket_statut"] ==
         [("api_ticket_statut", "api:ZZTS_ASS", ADMIN)] and any(t[0] == "ticket_statut" and t[3].startswith("nouveau->en_cours")
                                                               for t in traces), traces)
    avant = en_attente()
    s, b = simuler_statut(ref, "nouveau")
    show("transition interdite : 409 a la simulation, aucune carte", s == 409 and en_attente() == avant, (s, b))

    print("== 2 et 3. E-mail apres le clic seulement ==")
    with sonde_smtp() as hits:
        tid, ref = ouvrir("resolution", salarie("r"), statut="en_cours")
        base = calme(hits)
        cid = proposer_statut(ref, "resolu")
        show("resolution : la carte annonce l'e-mail", lignes(carte_de(adm, cid)[1])["notification"].startswith("oui"),
             carte_de(adm, cid))
        show("resolution : rien n'est envoye avant le clic", envois(hits, base + 1, 2) == base, hits)
        s, b = cliquer(adm, cid)
        show("resolution : resolu, un e-mail apres le clic", s == 200 and etat(tid)[0] == "resolu"
             and envois(hits, base + 1) == base + 1, (s, b, len(hits) - base))

        tid, ref = ouvrir("commentaire")
        base, depuis = calme(hits), dernier_audit()
        s, b = simuler_texte(ref)
        show("commentaire : 202, carte proposee, rien d'ecrit", s == 202 and b["simulation"] is True
             and b["confirmation"]["operation"] == "ticket_commentaire.ajouter" and etat(tid)[2] == [], (s, b))
        cid = b["confirmation"]["id"]
        carte = carte_de(adm, cid)[1]
        vu = lignes(carte)
        show("carte : texte complet et destinataire", vu["contenu"] == TEXTE and vu["statut_ticket"] == "nouveau"
             and vu["notification"] == "Salari\u00e9 (Camille ZZTSa) - e-mail sobre sans le texte du commentaire"
             and "@" not in str(carte), carte)
        show("commentaire : rien n'est envoye avant le clic", envois(hits, base + 1, 2) == base, len(hits) - base)
        sorties = []
        fils = [threading.Thread(target=lambda: sorties.append(cliquer(adm, cid, carte["empreinte"])[0])) for _ in range(2)]
        [f.start() for f in fils]
        [f.join() for f in fils]
        show("double clic simultane : un 200, un 409", sorted(sorties) == [200, 409], sorties)
        show("clic de plus : 409", cliquer(adm, cid, carte["empreinte"])[0] == 409)
        show("un seul commentaire, public, signe par la personne", etat(tid)[2] == [(admin_id, False, TEXTE)], etat(tid))
        show("un seul e-mail", envois(hits, base + 1) == base + 1, len(hits) - base)
        traces = audits(ref, depuis)
        show("audit du commentaire sans texte", [t[0] for t in traces].count("api_ticket_commentaire") == 1
             and "ticket_commentaire" in [t[0] for t in traces] and "ZZTS_TEXTE" not in str(traces), traces)

    with Session(engine) as s:
        show("premiere reponse datee", s.get(Ticket, tid).premiere_reponse_le is not None)
    s, portail = call("GET", f"/tickets/{tid}", cookie=dem)
    show("portail du salarie : Support informatique", s == 200
         and [c["auteur"] for c in portail["commentaires"]] == ["Support informatique"], (s, portail))
    s, ecran = call("GET", f"/tickets/{tid}", cookie=adm)
    show("ecran informatique : la personne qui a valide, sans mention en plus", s == 200
         and ecran["commentaires"][0]["auteur_account_id"] == admin_id, ecran["commentaires"])

    print("== 4. Droits et refus, aucune carte ==")
    tid, ref = ouvrir("droits")
    avant = en_attente()
    ancien = assistant(adm, adm, "ZZTS_ECR", ["tickets_lecture"])
    with Session(engine) as s:   # jeton assistant deja porteur de tickets_ecriture (cree hors de l'interface)
        t = s.exec(select(ApiToken).where(ApiToken.nom == "ZZTS_ECR")).one()
        t.droits = "tickets_lecture,tickets_ecriture,tickets_interne"
        s.add(t)
        s.commit()
    show("tickets_ecriture sans tickets_suivi_ecriture : statut 403", simuler_statut(ref, "en_cours", ancien)[0] == 403)
    show("tickets_ecriture sans tickets_suivi_ecriture : commentaire 403", simuler_texte(ref, qui=ancien)[0] == 403)
    show("assistant sans dry_run : 403", simuler_statut(ref, "en_cours", suffixe="")[0] == 403
         and simuler_texte(ref, suffixe="")[0] == 403)
    show("note interne : 403", simuler_texte(ref, interne=True)[0] == 403)
    show("au nom du demandeur : 403", simuler_texte(ref, auteur_type="demandeur")[0] == 403)
    for nom, cookie in (("rh", rh), ("lecture", lec)):
        role = "lecture" if nom == "lecture" else nom
        qui = assistant(cookie, adm, "ZZTS_" + nom.upper(), SUIVI + ["assets_lecture", "revues_lecture"], roles=(role,))
        show(f"role {nom} : 403", simuler_statut(ref, "en_cours", qui)[0] == 403
             and simuler_texte(ref, qui=qui)[0] == 403)
    for chemin, methode, corps in ((f"/v1/tickets/{ref}", "PUT", {"titre": "ZZTS"}),
                                   (f"/v1/tickets/{ref}/pieces-jointes", "POST", {}),
                                   (f"/v1/tickets/{ref}/proposition", "PUT", {"indisponible": True})):
        s, b = call(methode, chemin + "?dry_run=true", corps, **ia)
        show(f"{methode} {chemin.rsplit('/', 1)[-1] if 'ZZTS' in chemin else chemin} : 403", s == 403, (chemin, s, b))
    show("statut inconnu ou texte refuse : 422", simuler_statut(ref, "zzts")[0] == 422
         and simuler_texte(ref, "a\u202eb")[0] == 422 and simuler_texte(ref, "a\tb")[0] == 422
         and simuler_texte(ref, "x" * 4001)[0] == 422 and simuler_texte(ref, "   ")[0] == 422)
    sid, sref = ouvrir("securite")
    s, b = call("POST", f"/tickets/{sid}/securite/niveau", {"niveau_securite": "signale"}, cookie=adm)
    assert s == 200, (s, b)
    show("ticket signale : 403", simuler_statut(sref, "en_cours")[0] == 403 and simuler_texte(sref)[0] == 403)
    s, b = call("POST", f"/tickets/{sid}/securite/niveau", {"niveau_securite": "incident"}, cookie=adm)
    show("ticket incident : 403", s == 200 and simuler_statut(sref, "en_cours")[0] == 403, (s, b))
    show("aucune carte et rien d'ecrit", en_attente() == avant and etat(tid) == ("nouveau", "aucun", []), etat(tid))
    s, b = call("POST", "/integrations/tokens", {"nom": "ZZTS_OUTIL_SUIVI", "source": "zzts-outil-suivi", "droits": SUIVI,
                                                 "duree_jours": 30, "usage": "outil", "portee_globale": True}, cookie=adm)
    show("jeton outil avec le droit : refuse a la creation", s == 422, (s, b))
    _, outil_herite = jeton(adm, "ZZTS_HERITE", ["tickets_lecture"], assistant=False)
    with Session(engine) as s:
        t = s.exec(select(ApiToken).where(ApiToken.nom == "ZZTS_HERITE")).one()
        t.droits = "tickets_lecture,tickets_suivi_ecriture"
        s.add(t)
        s.commit()
    show("jeton outil portant le droit en base : n'en tire rien", call(
        "POST", f"/v1/tickets/{ref}/statut", {"statut": "en_cours"}, bearer=outil_herite)[0] == 403 and call(
        "POST", f"/v1/tickets/{ref}/commentaires", {"contenu": "ZZTS"}, bearer=outil_herite)[0] == 403)

    print("== 5. Portee ==")
    limite = assistant(adm, adm, "ZZTS_B", SUIVI, entites=[ents["B"]])
    show("ticket hors entite : 404", simuler_statut(ref, "en_cours", limite)[0] == 404
         and simuler_texte(ref, qui=limite)[0] == 404)
    show("ticket inexistant : 404", simuler_statut("TKT-ZZTS-0000", "en_cours")[0] == 404)
    aid, aref = ouvrir("deja anonymise")
    with Session(engine) as s:
        svc.anonymiser_ticket(s, s.get(Ticket, aid))
        s.commit()
        aref = s.get(Ticket, aid).reference
    show("ticket anonymise : 404", simuler_statut(aref, "en_cours")[0] == 404 and simuler_texte(aref)[0] == 404)
    cid = proposer_texte(ref)
    show("autre compte informatique : lecture et clic 404", carte_de(autre_it, cid)[0] == 404
         and cliquer(autre_it, cid, "0" * 64)[0] == 404 and etat(tid)[2] == [])

    print("== cartes d'un meme ticket ==")
    c_statut = proposer_statut(ref, "en_cours")
    show("statut et commentaire coexistent", carte_en_base(cid)[0] == carte_en_base(c_statut)[0] == "en_attente")
    c2 = proposer_texte(ref, "ZZTS second")
    show("un second commentaire remplace le premier", vide_et(cid, "annulee") and carte_en_base(c2)[0] == "en_attente")

    print("== 6. Situation changee entre la carte et le clic ==")

    def ecran(ticket_id, chemin, corps):
        s, b = call("POST", f"/tickets/{ticket_id}/{chemin}", corps, cookie=adm)
        assert s == 200, (s, b)

    def signale_en_base(ticket_id):
        with Session(engine) as s:
            t = s.get(Ticket, ticket_id)
            t.niveau_securite = "signale"
            s.add(t)
            s.commit()

    def sans_adresse(ticket_id):
        with Session(engine) as s:
            u = s.get(User, s.get(Ticket, ticket_id).user_id)
            u.email = None
            s.add(u)
            s.commit()

    cas = (("statut change a l'ecran", lambda t: ecran(t, "statut", {"statut": "en_cours"})),
           ("ticket annule", lambda t: ecran(t, "statut", {"statut": "annule"})),
           ("passe signale a l'ecran", lambda t: ecran(t, "securite/niveau", {"niveau_securite": "signale"})),
           ("passe signale sans annulation de carte", signale_en_base),
           ("salarie prive d'adresse", sans_adresse))
    with sonde_smtp() as hits:
        for n, (nom, changer) in enumerate(cas):
            for genre in ("statut", "commentaire"):
                tid, ref = ouvrir(nom, salarie(f"v{n}{genre}"))
                cid = proposer_statut(ref, "en_cours") if genre == "statut" else proposer_texte(ref)
                empreinte = carte_de(adm, cid)[1]["empreinte"]
                changer(tid)
                attendu, base = etat(tid), calme(hits)
                s, b = cliquer(adm, cid, empreinte)
                show(f"{nom} ({genre}) : 409, carte annulee, rien d'ecrit", s == 409 and vide_et(cid, "annulee")
                     and etat(tid) == attendu and envois(hits, base + 1, 0.5) == base, (s, b, carte_en_base(cid)))

        tid, ref = ouvrir("signale annule la carte", salarie("s1"))
        cid = proposer_texte(ref)
        ecran(tid, "securite/niveau", {"niveau_securite": "signale"})
        show("passage en signale : carte videe aussitot", vide_et(cid, "annulee"), carte_en_base(cid))

        for genre in ("statut", "commentaire"):
            tid, ref = ouvrir("anonymise avant clic", salarie("an" + genre), statut="en_cours")
            cid = proposer_statut(ref, "resolu") if genre == "statut" else proposer_texte(ref)
            empreinte, base = carte_de(adm, cid)[1]["empreinte"], calme(hits)
            with Session(engine) as s:
                svc.anonymiser_ticket(s, s.get(Ticket, tid))
                s.commit()
            s, b = cliquer(adm, cid, empreinte)
            show(f"anonymise ({genre}) : refus, carte videe, rien d'ecrit", s in (404, 409) and vide_et(cid, "annulee")
                 and etat(tid)[2] == [] and envois(hits, base + 1, 0.5) == base, (s, b, etat(tid)))

        print("== journal d'audit occupe ==")
        for genre in ("statut", "commentaire"):
            tid, ref = ouvrir("journal occupe", salarie("j" + genre), statut="en_cours")
            cid = proposer_statut(ref, "resolu") if genre == "statut" else proposer_texte(ref)
            carte = carte_de(adm, cid)[1]
            avant, base, depuis = etat(tid), calme(hits), dernier_audit()
            with journal_bloque():
                s, b = cliquer(adm, cid, carte["empreinte"])
            show(f"journal occupe ({genre}) : 503, rien d'ecrit, carte gardee", s == 503 and etat(tid) == avant
                 and carte_en_base(cid)[0] == "en_attente" and carte_en_base(cid)[1] is not None, (s, b, etat(tid)))
            show(f"journal occupe ({genre}) : aucun e-mail, aucune trace metier",
                 envois(hits, base + 1, 2) == base and not any(t[0].endswith(genre) for t in audits(ref, depuis)),
                 audits(ref, depuis))
            s, b = cliquer(adm, cid, carte["empreinte"])
            show(f"journal libre ({genre}) : validee, un e-mail", s == 200 and envois(hits, base + 1) == base + 1, (s, b))

    print("== aucun interblocage (anonymisation et niveau de securite) ==")

    def anonymiser(session, ticket):
        svc.anonymiser_ticket(session, ticket)

    def signaler(session, ticket):
        svc.changer_niveau_securite(session, session.get(Account, admin_id), ticket.id, "signale", commit=False,
                                    ecrire_audit=False)

    n = 0
    for nom_action, action in (("anonymisation", anonymiser), ("niveau de securite", signaler)):
        for genre in ("statut", "commentaire"):
            for carte_prise in (False, True):
                n += 1
                tid, ref = ouvrir("verrous", salarie(f"d{n}"))
                cid = proposer_statut(ref, "en_cours") if genre == "statut" else proposer_texte(ref)
                empreinte, sortie, erreurs = carte_de(adm, cid)[1]["empreinte"], [], []
                fil = threading.Thread(target=lambda: sortie.append(cliquer(adm, cid, empreinte)[0]))
                with Session(engine) as s:
                    t = s.exec(select(Ticket).where(Ticket.id == tid).with_for_update()).one()
                    if carte_prise:
                        fil.start()
                        time.sleep(0.7)
                    try:
                        # Toute attente de verrou echoue aussitot : sinon PostgreSQL sacrifie le clic et cache l'interblocage.
                        s.exec(text("SET LOCAL lock_timeout = '50ms'"))
                        action(s, t)
                        s.flush()
                    except Exception as exc:  # noqa: BLE001
                        erreurs.append(type(exc).__name__)
                        s.rollback()
                    if not carte_prise:
                        fil.start()
                        time.sleep(0.7)
                    attend = fil.is_alive()
                    s.commit()
                fil.join()
                show(f"{nom_action} d'abord ({genre}, carte {'tenue' if carte_prise else 'libre'}) : sans interblocage, refus",
                     attend and not erreurs and sortie and sortie[0] in (404, 409) and vide_et(cid, "annulee")
                     and etat(tid)[2] == [] and etat(tid)[0] != "en_cours", (attend, erreurs, sortie, etat(tid)))

            n += 1
            tid, ref = ouvrir("clic d'abord", salarie(f"d{n}"))
            cid = proposer_statut(ref, "en_cours") if genre == "statut" else proposer_texte(ref)
            erreurs, attentes = [], []

            def a_part():
                try:
                    with Session(engine) as autre:
                        action(autre, autre.exec(select(Ticket).where(Ticket.id == tid).with_for_update()).one())
                        autre.commit()
                except Exception as exc:  # noqa: BLE001
                    erreurs.append(type(exc).__name__)

            fil = threading.Thread(target=a_part)
            with Session(engine) as s:
                conf = s.get(Confirmation, cid)
                clic = confirmations.Clic(account=s.get(Account, conf.account_id), jti=conf.jti, empreinte=conf.empreinte)
                commit = s.commit

                def commit_pendant_l_action():
                    if not attentes:
                        fil.start()
                        time.sleep(0.7)
                        attentes.append(fil.is_alive())
                    commit()

                s.commit = commit_pendant_l_action
                recu = confirmations.valider(s, cid, clic)
            fil.join()
            show(f"clic d'abord ({genre}, puis {nom_action}) : sans interblocage, les deux passent",
                 attentes == [True] and not erreurs and recu["statut"] == "validee" and vide_et(cid, "validee"),
                 (attentes, erreurs, recu["statut"]))

    print("== 7. Jeton outil inchange ==")
    _, outil = jeton(adm, "ZZTS_OUTIL", ["tickets_ecriture", "tickets_interne"], assistant=False)
    tid, ref = ouvrir("outil")
    depuis = dernier_audit()
    s, b = call("POST", f"/v1/tickets/{ref}/statut", {"statut": "en_cours"}, bearer=outil)
    show("outil : statut ecrit, ticket rendu", s == 200 and b["titre"] == "ZZTS outil" and b["statut"] == "en_cours"
         and etat(tid)[0] == "en_cours", (s, b))
    reponses = [call("POST", f"/v1/tickets/{ref}/commentaires", corps, bearer=outil) for corps in (
        {"contenu": "ZZTS it", "auteur_type": "it"}, {"contenu": "ZZTS note", "interne": True},
        {"contenu": "ZZTS demandeur"})]
    show("outil : public, interne et demandeur ecrits", [r[0] for r in reponses] == [201] * 3
         and all(set(r[1]) == {"id", "interne", "cree_le"} for r in reponses)
         and etat(tid)[2] == [(None, False, "ZZTS it"), (None, True, "ZZTS note"), (None, False, "ZZTS demandeur")],
         (reponses, etat(tid)))
    traces = audits(ref, depuis)
    show("outil : traces du jeton inchangees", [(t[0], t[1]) for t in traces] == [("ticket_statut", "api:ZZTS_OUTIL")]
         + [("ticket_commentaire", "api:ZZTS_OUTIL")] * 3, traces)
    s, b = call("POST", f"/v1/tickets/{ref}/statut?dry_run=true", {"statut": "en_attente"}, bearer=outil)
    show("outil : dry_run ignore comme avant, ecrit", s == 200 and etat(tid)[0] == "en_attente", (s, b))


try:
    cleanup()
    main()
finally:
    cleanup()
print(f"\n{'OK' if fails == 0 else 'ECHEC'} : {fails} echec(s)")
sys.exit(1 if fails else 0)
