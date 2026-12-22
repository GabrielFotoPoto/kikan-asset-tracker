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

"""Regroupement de campagne (lot 2 anti-phishing de masse) : un mail identique recu en nombre ne cree qu'un ticket parent.

Couvre : desactive par defaut, regroupement dans la fenetre, rejeu idempotent, mails qui ne se regroupent jamais (autre objet,
autre entite, canal api, signalement de securite, objet generique), simulation, concurrence reelle (30 appels simultanes),
parent resolu ou hors fenetre, compteur de securite (une campagne = un ticket), droits (jeton sans droit, lecture seule,
perimetre, salarie, informatique), absence de donnee personnelle dans l'audit et les reponses, anonymisation (empreinte et mails
regroupes effaces). Donnees fictives uniquement (ZZCA, @exemple.test)."""
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from datetime import timedelta

from sqlmodel import Session as _S, select as _sel

from app.db import engine
from app.models import AuditLog, Setting, Ticket, TicketMailRegroupe, utcnow
from app.tickets import anonymiser_ticket

BASE = os.environ.get("TEST_BASE_URL", "http://127.0.0.1:8000")
ADMIN_USER = os.environ["TEST_ADMIN_USER"]
ADMIN_PASS = os.environ["TEST_ADMIN_PASSWORD"]

ok_count = 0
fail_count = 0


def show(label, cond, detail=""):
    global ok_count, fail_count
    if cond:
        ok_count += 1
        print(f"PASS  {label}")
    else:
        fail_count += 1
        print(f"FAIL  {label} -- {detail}")


def j(method, path, body=None, token=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw.decode("utf-8")) if raw else None
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw.decode("utf-8")) if raw else None
        except Exception:
            return e.code, raw.decode("utf-8", "replace")


def login(u, p):
    s, r = j("POST", "/auth/login", {"username": u, "password": p})
    assert s == 200, (s, r)
    return r


def make_token(nom, droits, entites, globale=False):
    s, r = j("POST", "/integrations/tokens", {
        "nom": nom, "source": "zz_campagne", "droits": droits,
        "portee_globale": globale, "entites": entites, "jours": 30,
    }, tok_it)
    assert s in (200, 201), (s, r)
    return r["jeton"]


def mail(ext, titre, user_email, token, *, nature="autre", canal="email", dry="", extra=None):
    corps = {"nature_code": nature, "titre": titre, "canal": canal, "demandeur_email": user_email,
             "description": "ZZ corps fictif"}
    corps.update(extra or {})
    return j("PUT", f"/v1/tickets/{ext}{dry}", corps, token)


def etat(r):
    """Etat d'un resultat de PUT : 'regroupe' pour un mail regroupe (resultat modifie et regroupe vrai), sinon le resultat."""
    if isinstance(r, dict) and r.get("regroupe") is True:
        assert r.get("resultat") == "modifie", r
        return "regroupe"
    return r.get("resultat") if isinstance(r, dict) else None


def fiche(ref, token):
    return j("GET", f"/v1/tickets/{ref}", token=token)


def compteurs():
    return j("GET", "/tickets/compteurs", token=tok_it)[1]


tok_it = login(ADMIN_USER, ADMIN_PASS)["access_token"]
CLES_REGLAGES = ("tickets_campagne_fenetre_h", "tickets_campagne_seuil")


def lire_reglages_bruts():
    with _S(engine) as ses:
        return {c: (ses.get(Setting, c).value if ses.get(Setting, c) else None) for c in CLES_REGLAGES}


def poser_reglages_bruts(valeurs):
    with _S(engine) as ses:
        for c, v in valeurs.items():
            ligne = ses.get(Setting, c)
            if v is None and ligne is not None:
                ses.delete(ligne)
            elif v is not None:
                ses.merge(Setting(key=c, value=v))
        ses.commit()


REGLAGES_INITIAUX = lire_reglages_bruts()
poser_reglages_bruts({c: None for c in CLES_REGLAGES})  # reglages jamais ecrits : les valeurs par defaut s'appliquent
DOMAINE = "exemple.test"

print("== 1. Mise en place ==")
s, ent_a = j("POST", "/entites", {"code": "ZZCA", "nom": "ZZ Campagne A"}, tok_it)
assert s in (200, 201), ent_a
s, ent_b = j("POST", "/entites", {"code": "ZZCB", "nom": "ZZ Campagne B"}, tok_it)
assert s in (200, 201), ent_b
users = {}
for cle, ent in (("alice", ent_a), ("bob", ent_a), ("carol", ent_a), ("dave", ent_b)):
    s, u = j("POST", "/users", {"matricule": f"ZZCA-{cle.upper()}", "nom": f"ZZCA_{cle}", "prenom": "ZZ",
                                "email": f"zzca.{cle}@{DOMAINE}", "entite_id": ent["id"]}, tok_it)
    assert s in (200, 201), u
    users[cle] = u
mel = {cle: f"zzca.{cle}@{DOMAINE}" for cle in users}
tok_rw_a = make_token("ZZ CA RW A", ["tickets_lecture", "tickets_ecriture"], [ent_a["id"]])
tok_int_a = make_token("ZZ CA INT A", ["tickets_lecture", "tickets_ecriture", "tickets_interne"], [ent_a["id"]])
tok_ro_a = make_token("ZZ CA RO A", ["tickets_lecture"], [ent_a["id"]])
tok_rw_b = make_token("ZZ CA RW B", ["tickets_lecture", "tickets_ecriture"], [ent_b["id"]])
tok_param = make_token("ZZ CA PARAM", ["parametrage_lecture"], [], globale=True)


def ecrire_seuil(n):
    _, cur = j("GET", "/parametres/tickets", token=tok_it)
    return j("PUT", "/parametres/tickets", {"cloture_auto_jours": cur["cloture_auto_jours"], "campagne_seuil": n}, tok_it)


def ecrire_fenetre(heures):
    _, cur = j("GET", "/parametres/tickets", token=tok_it)
    return j("PUT", "/parametres/tickets", {"cloture_auto_jours": cur["cloture_auto_jours"],
                                            "campagne_fenetre_heures": heures}, tok_it)


print("== 2. Defaut : actif 48 h, seuil de 5 tickets ==")
s, par = j("GET", "/parametres/tickets", token=tok_it)
show("reglages jamais ecrits : fenetre 48 h et seuil 5", s == 200 and par.get("campagne_fenetre_heures") == 48
     and par.get("campagne_seuil") == 5, par)
SUJET_SEUIL = "ZZ Votre colis est bloque : payez les frais de douane"
res_seuil = [mail(f"ZZCA-SEUIL-{i}", SUJET_SEUIL, mel[["alice", "bob", "carol"][i % 3]], tok_rw_a) for i in range(1, 9)]
etats_seuil = [etat(r[1]) for r in res_seuil]
show("seuil 5 : les 5 premiers mails gardent chacun leur ticket, les 3 suivants sont regroupes",
     etats_seuil == ["cree"] * 5 + ["regroupe"] * 3, etats_seuil)
refs_seuil = [r[1]["reference"] for r in res_seuil]
show("les mails regroupes rejoignent le PREMIER ticket de la campagne", set(refs_seuil[5:]) == {refs_seuil[0]}
     and len(set(refs_seuil[:5])) == 5, refs_seuil)
show("nb_mails du premier ticket = 1 + 3 regroupes ; les 4 autres tickets restent a 1",
     fiche(refs_seuil[0], tok_int_a)[1]["nb_mails"] == 4
     and all(fiche(r, tok_int_a)[1]["nb_mails"] == 1 for r in refs_seuil[1:5]))
s, rej = mail("ZZCA-SEUIL-7", SUJET_SEUIL, mel["alice"], tok_rw_a)
show("rejeu d'un mail regroupe a partir du seuil : inchange", s == 200 and rej["resultat"] == "inchange", rej)
j("POST", f"/tickets/{res_seuil[0][1]['id']}/statut", {"statut": "en_cours"}, tok_it)
j("POST", f"/tickets/{res_seuil[0][1]['id']}/statut", {"statut": "resolu"}, tok_it)
s, apres_res = mail("ZZCA-SEUIL-9", SUJET_SEUIL, mel["bob"], tok_rw_a)
show("premier ticket resolu : il ne reste que 4 tickets ouverts, le mail suivant garde son ticket",
     s == 200 and apres_res["resultat"] == "cree", apres_res)
st, _ = ecrire_fenetre(0)
s, off = mail("ZZCA-OFF-1", "ZZ Facture impayee urgente OFF", mel["alice"], tok_rw_a)
s2, off2 = mail("ZZCA-OFF-2", "ZZ Facture impayee urgente OFF", mel["bob"], tok_rw_a)
show("fenetre 0 : desactive, deux mails identiques = deux tickets", off["resultat"] == "cree" and off2["resultat"] == "cree")
ecrire_fenetre(48)

print("== 3. Bornes du reglage ==")
for h in (1, 23, 73, 500, -1):
    st, _ = ecrire_fenetre(h)
    show(f"fenetre {h} h refusee (422)", st == 422, st)
st, _ = ecrire_fenetre(48)
show("fenetre 48 h acceptee", st == 200, st)
s, par = j("GET", "/parametres/tickets", token=tok_it)
show("lecture : 48", par.get("campagne_fenetre_heures") == 48, par)
s, lu = j("GET", "/v1/parametres/tickets", token=tok_param)
show("GET /v1/parametres/tickets expose campagne_fenetre_heures", s == 200 and lu.get("campagne_fenetre_heures") == 48, (s, lu))

for n in (0, 51, -1):
    st, _ = ecrire_seuil(n)
    show(f"seuil {n} refuse (422)", st == 422, st)
st, _ = ecrire_seuil(1)
show("seuil 1 accepte (le deuxieme mail est deja regroupe : cas des sections suivantes)", st == 200, st)
s, par = j("GET", "/parametres/tickets", token=tok_it)
show("lecture : seuil 1", par.get("campagne_seuil") == 1, par)
s, lu = j("GET", "/v1/parametres/tickets", token=tok_param)
show("GET /v1/parametres/tickets expose campagne_seuil", s == 200 and lu.get("campagne_seuil") == 1, (s, lu))
s, _ = j("PUT", "/parametres/tickets", {"cloture_auto_jours": 7, "campagne_seuil": 3}, tok_ro_a)
show("jeton /v1 refuse sur le reglage (401)", s == 401, s)

print("== 4. Regroupement dans la fenetre ==")
SUJET = "ZZ Facture impayee : regularisez maintenant"
s, p = mail("ZZCA-C1-1", SUJET, mel["alice"], tok_rw_a)
show("premier mail : cree le parent", s == 200 and p["resultat"] == "cree", p)
ref = p["reference"]
avant = compteurs()
s, g = mail("ZZCA-C1-2", "RE : " + SUJET.upper(), mel["bob"], tok_rw_a)
show("second mail (autre expediteur, RE:, casse) : regroupe dans le parent, aucun ticket cree",
     s == 200 and etat(g) == "regroupe" and g["reference"] == ref and g["id"] == p["id"] and g["nb_mails"] == 2, g)
s, g3 = mail("ZZCA-C1-3", "TR: " + SUJET, mel["carol"], tok_rw_a, nature="demande_service", extra={"criticite": "critique"})
show("troisieme mail, autre nature et criticite annoncees : regroupe, nb_mails 3",
     s == 200 and etat(g3) == "regroupe" and g3["nb_mails"] == 3, g3)
s, rejeu = mail("ZZCA-C1-2", "RE : " + SUJET.upper(), mel["bob"], tok_rw_a)
show("rejeu d'un mail regroupe : inchange, rien n'est compte", s == 200 and rejeu["resultat"] == "inchange"
     and rejeu["reference"] == ref and rejeu["nb_mails"] is None, rejeu)
s, rejeu0 = mail("ZZCA-C1-1", SUJET, mel["alice"], tok_rw_a)
show("rejeu du mail parent : inchange, rien n'est compte", s == 200 and rejeu0["resultat"] == "inchange", rejeu0)
s, f = fiche(ref, tok_int_a)
show("fiche : nb_mails = 3, nature et criticite du parent inchangees",
     s == 200 and f["nb_mails"] == 3 and f["nature_code"] == "autre" and f["criticite"] == "moyenne"
     and f["niveau_securite"] == "aucun", f)
notes = [c for c in f.get("commentaires", []) if c["interne"]]
show("deux notes internes (une par mail regroupe), sans objet ni adresse",
     len(notes) == 2 and all("Mail n" in c["contenu"] and DOMAINE not in c["contenu"] and "Facture" not in c["contenu"]
                             for c in notes), notes)
s, f_ro = fiche(ref, tok_ro_a)
show("lecture seule : voit nb_mails, aucune note interne",
     s == 200 and f_ro["nb_mails"] == 3 and not [c for c in f_ro["commentaires"] if c["interne"]], f_ro)
apres = compteurs()
show("compteurs : aucun ticket de plus pour les mails regroupes", apres["nouveaux"] == avant["nouveaux"], (avant, apres))
s, lst = j("GET", "/v1/tickets?limit=500", token=tok_ro_a)
show("liste /v1/tickets : un ticket pour la campagne, nb_mails present",
     s == 200 and len([t for t in lst if t["reference"] == ref]) == 1 and all("nb_mails" in t for t in lst), s)
show("aucune empreinte dans les reponses (fiche, liste)", "empreinte" not in json.dumps(f) and "empreinte" not in json.dumps(lst))
s, itl = j("GET", "/tickets", token=tok_it)
parent_it = next((t for t in itl["items"] if t["reference"] == ref), {})
show("liste informatique : nb_mails = 3, pas d'empreinte",
     parent_it.get("nb_mails") == 3 and "empreinte" not in json.dumps(parent_it), parent_it)

print("== 5. Mails qui ne se regroupent jamais ==")
s, x = mail("ZZCA-N-1", SUJET + " bis", mel["alice"], tok_rw_a)
show("autre objet : nouveau ticket", s == 200 and x["resultat"] == "cree" and x["reference"] != ref, x)
s, x = mail("ZZCA-N-2", SUJET, mel["dave"], tok_rw_b)
show("autre entite, meme objet et meme domaine : nouveau ticket (jamais de regroupement entre entites)",
     s == 200 and x["resultat"] == "cree" and x["reference"] != ref, x)
s, x = mail("ZZCA-N-3", SUJET, mel["alice"], tok_rw_a, canal="api")
show("canal api : jamais regroupe", s == 200 and x["resultat"] == "cree" and x["reference"] != ref, x)
s, x = mail("ZZCA-N-4", SUJET, mel["alice"], tok_rw_a, nature="message_suspect")
show("nature de securite : son propre ticket", s == 200 and x["resultat"] == "cree" and x["reference"] != ref, x)
s, x = mail("ZZCA-N-5", SUJET, mel["alice"], tok_rw_a, extra={"signaler_securite": True})
show("signaler_securite : son propre ticket", s == 200 and x["resultat"] == "cree" and x["reference"] != ref, x)
s, x1 = mail("ZZCA-N-6", "Demande par e-mail", mel["alice"], tok_rw_a)
s, x2 = mail("ZZCA-N-7", "Demande par e-mail", mel["bob"], tok_rw_a)
show("objet generique : jamais regroupe", x1["resultat"] == "cree" and x2["resultat"] == "cree", (x1, x2))
s, x1 = mail("ZZCA-N-8", "Panne PC", mel["alice"], tok_rw_a)
s, x2 = mail("ZZCA-N-9", "Panne PC", mel["bob"], tok_rw_a)
show("objet trop court : jamais regroupe", x1["resultat"] == "cree" and x2["resultat"] == "cree", (x1, x2))
s, x = mail("ZZCA-N-10", SUJET, "zzca.inconnu@" + DOMAINE, tok_rw_a)
show("expediteur inconnu : son propre ticket, jamais dans la campagne des salaries",
     s == 200 and x["resultat"] == "cree" and x["reference"] != ref, (s, x))
s, ast = j("POST", "/assets", {"identifiant_interne": "ZZCA-PC-1", "type": "PC portable", "marque": "ZZ", "modele": "ZZ1",
                                "numero_serie": "ZZCA-SN-1", "entite_id": ent_a["id"]}, tok_it)
j("POST", "/assignments", {"user_id": users["carol"]["id"], "asset_ids": [ast["id"]]}, tok_it)
s, x = mail("ZZCA-N-11", SUJET, mel["alice"], tok_rw_a, extra={"asset_identifiant": "ZZCA-PC-1"})
show("materiel d'un autre salarie sans confirmation : 409, comme hors campagne (le controle ne depend pas de la campagne)",
     s == 409, (s, x))
s, x = mail("ZZCA-N-11", SUJET, mel["alice"], tok_rw_a, extra={"asset_identifiant": "ZZCA-PC-1", "materiel_hors_affectation": True})
show("meme mail avec la confirmation hors affectation : regroupe", s == 200 and etat(x) == "regroupe" and x["nb_mails"] == 4, (s, x))
s, f = fiche(ref, tok_int_a)
show("rien de cela n'a touche au parent : nb_mails = 4 (un seul mail regroupe en plus, le 409 n'a rien compte)", f["nb_mails"] == 4, f)

print("== 6. Simulation ==")
s, d = mail("ZZCA-DRY-1", SUJET, mel["alice"], tok_rw_a, dry="?dry_run=1")
show("dry_run : regroupe simule (nb_mails 5), id null", s == 200 and d["simulation"] is True and etat(d) == "regroupe"
     and d["nb_mails"] == 5 and d["id"] is None, d)
s, f = fiche(ref, tok_int_a)
show("dry_run : rien ecrit (nb_mails reste 4)", f["nb_mails"] == 4, f)
s, rej = mail("ZZCA-DRY-1", SUJET, mel["alice"], tok_rw_a)
show("apres le dry_run, le vrai mail est bien regroupe (nb_mails 5)",
     s == 200 and etat(rej) == "regroupe" and rej["nb_mails"] == 5, rej)

print("== 7. Concurrence reelle ==")


def lancer(n, fabrique):
    sortie = [None] * n
    barriere = threading.Barrier(n)

    def travail(i):
        barriere.wait()
        sortie[i] = fabrique(i)
    fils = [threading.Thread(target=travail, args=(i,)) for i in range(n)]
    for t in fils:
        t.start()
    for t in fils:
        t.join()
    return sortie


SUJET2 = "ZZ Votre compte sera suspendu sous 24 heures"
cles = ["alice", "bob", "carol"]
res = lancer(30, lambda i: mail(f"ZZCA-RACE-{i}", SUJET2, mel[cles[i % 3]], tok_rw_a))
codes = [r[0] for r in res]
etats = [etat(r[1]) for r in res]
show("30 mails simultanes d'une meme nouvelle campagne : tous acceptes", all(c == 200 for c in codes), codes)
show("exactement un parent cree, 29 regroupes", etats.count("cree") == 1 and etats.count("regroupe") == 29, etats)
refs = {r[1]["reference"] for r in res if isinstance(r[1], dict) and r[1].get("reference")}
show("une seule reference pour les 30 mails", len(refs) == 1, refs)
rref = refs.pop() if refs else None
s, f = fiche(rref, tok_int_a) if rref else (0, {})
show("nb_mails = 30 (aucun mail perdu ni compte deux fois)", f.get("nb_mails") == 30, f.get("nb_mails"))
internes = [c for c in f.get("commentaires", []) if c["interne"]]
show("notes internes plafonnees : 24 notes de mail (2 a 25) + 1 note de plafond", len(internes) == 25, len(internes))
tous = j("GET", "/v1/tickets?limit=500", token=tok_ro_a)[1]
show("un seul ticket en base pour la campagne", len([t for t in tous if t["reference"] == rref]) == 1, rref)

SUJET3 = "ZZ Colis en attente de livraison cliquez ici"
res = lancer(12, lambda i: mail("ZZCA-RACE-MEME", SUJET3, mel["alice"], tok_rw_a))
etats = [etat(r[1]) for r in res]
show("meme mail rejoue 12 fois en meme temps : un seul ticket, jamais deux comptes",
     etats.count("cree") == 1 and etats.count("inchange") == 11, etats)
res2 = lancer(12, lambda i: mail("ZZCA-RACE-MEME-2", SUJET3, mel["bob"], tok_rw_a))
etats2 = [etat(r[1]) for r in res2]
show("meme mail regroupe rejoue 12 fois en meme temps : compte une seule fois",
     etats2.count("regroupe") == 1 and etats2.count("inchange") == 11, etats2)
ref3 = next(r[1]["reference"] for r in res if r[1].get("reference"))
s, f = fiche(ref3, tok_int_a)
show("nb_mails = 2 apres ces rejeux", f.get("nb_mails") == 2, f.get("nb_mails"))

print("== 7 bis. Meme id_externe en parallele avec deux objets, rejeu en autre canal ==")
SUJET_A = "ZZ Alerte de securite : confirmez votre identite A"
SUJET_B = "ZZ Alerte de securite : confirmez votre identite B"
s, pa_ = mail("ZZCA-IC-PA", SUJET_A, mel["alice"], tok_rw_a)
s, pb_ = mail("ZZCA-IC-PB", SUJET_B, mel["alice"], tok_rw_a)
res = lancer(10, lambda i: mail("ZZCA-IC-MEME", SUJET_A if i % 2 else SUJET_B, mel["bob"], tok_rw_a))
etats = [etat(r[1]) for r in res]
show("meme id_externe, deux objets, 10 appels simultanes : tous 200, un seul regroupe, les autres inchange",
     all(r[0] == 200 for r in res) and etats.count("regroupe") == 1 and etats.count("inchange") == 9, (etats, [r[0] for r in res]))
total = fiche(pa_["reference"], tok_int_a)[1]["nb_mails"] + fiche(pb_["reference"], tok_int_a)[1]["nb_mails"]
show("le mail n'est compte qu'une fois dans l'ensemble des parents (1 + 1 + 1)", total == 3, total)
ref_ic = next(r[1]["reference"] for r in res if etat(r[1]) == "regroupe")
nb_avant = len(j("GET", "/v1/tickets?limit=500", token=tok_ro_a)[1])
s, api_ = mail("ZZCA-IC-MEME", SUJET_A, mel["bob"], tok_rw_a, canal="api")
show("rejeu d'un id_externe regroupe en canal api : inchange, sur le meme parent",
     s == 200 and api_["resultat"] == "inchange" and api_["reference"] == ref_ic, (s, api_))
show("rejeu en canal api : aucun ticket cree", len(j("GET", "/v1/tickets?limit=500", token=tok_ro_a)[1]) == nb_avant)

print("== 7 ter. Concurrence avec un seuil de 5 ==")
ecrire_seuil(5)
SUJET_S5 = "ZZ Remboursement en attente : saisissez vos coordonnees"
res = lancer(14, lambda i: mail(f"ZZCA-RACE5-{i}", SUJET_S5, mel[cles[i % 3]], tok_rw_a))
etats = [etat(r[1]) for r in res]
show("14 mails simultanes, seuil 5 : tous acceptes, exactement 5 tickets crees et 9 regroupes",
     all(r[0] == 200 for r in res) and etats.count("cree") == 5 and etats.count("regroupe") == 9, etats)
refs5 = [r[1]["reference"] for r in res if etat(r[1]) == "cree"]
nb5 = sorted(fiche(r, tok_int_a)[1]["nb_mails"] for r in refs5)
show("les 9 regroupes sont tous dans un seul ticket (le premier) : nb_mails 1, 1, 1, 1 et 10", nb5 == [1, 1, 1, 1, 10], nb5)
ecrire_seuil(1)

print("== 8. Securite a qualifier : une campagne = un ticket ==")
base = compteurs()["securite_a_qualifier"]
SUJET4 = "ZZ Message de la direction : virement a effectuer"
s, p4 = mail("ZZCA-SEC-1", SUJET4, mel["alice"], tok_rw_a)
for i in range(2, 8):
    mail(f"ZZCA-SEC-{i}", SUJET4, mel[cles[i % 3]], tok_rw_a)
s, nv = j("POST", f"/tickets/{p4['id']}/securite/niveau", {"niveau_securite": "signale", "sous_categorie": "phishing"}, tok_it)
show("l'informatique qualifie le parent en signale", s in (200, 201), (s, nv))
c = compteurs()["securite_a_qualifier"]
show("Securite a qualifier : +1 pour 7 mails (le parent seul)", c == base + 1, (base, c))
cp = compteurs()
show("compteurs : la campagne qualifiee est comptee une fois, avec son nombre de mails",
     cp["securite_campagnes"] == 1 and cp["securite_campagnes_mails"] == 7, cp)
tok_cpt = make_token("ZZ CA CPT", ["compteurs_tickets_lecture"], [ent_a["id"]])
s, cv = j("GET", "/v1/tickets/compteurs", token=tok_cpt)
show("GET /v1/tickets/compteurs expose securite_campagnes et securite_campagnes_mails",
     s == 200 and cv.get("securite_campagnes") == 1 and cv.get("securite_campagnes_mails") == 7, (s, cv))
s, g = mail("ZZCA-SEC-8", SUJET4, mel["bob"], tok_rw_a)
show("un mail de plus rejoint le parent signale, sans changer son niveau ni le compteur",
     s == 200 and etat(g) == "regroupe" and g["nb_mails"] == 8 and compteurs()["securite_a_qualifier"] == base + 1, g)
s, f = fiche(p4["reference"], tok_int_a)
show("ticket signale : texte masque en lecture /v1, nb_mails visible", f["texte_masque"] is True and f["nb_mails"] == 8, f)

print("== 9. Parent resolu, hors fenetre ==")
SUJET5 = "ZZ Mise a jour de securite obligatoire de votre boite"
s, p5 = mail("ZZCA-FIN-1", SUJET5, mel["alice"], tok_rw_a)
j("POST", f"/tickets/{p5['id']}/statut", {"statut": "en_cours"}, tok_it)
j("POST", f"/tickets/{p5['id']}/statut", {"statut": "resolu"}, tok_it)
s, n5 = mail("ZZCA-FIN-2", SUJET5, mel["bob"], tok_rw_a)
show("parent resolu : le mail suivant ouvre un nouveau parent",
     s == 200 and n5["resultat"] == "cree" and n5["reference"] != p5["reference"], n5)
SUJET6 = "ZZ Document partage avec vous : consultez-le"
s, p6 = mail("ZZCA-EXP-1", SUJET6, mel["alice"], tok_rw_a)
with _S(engine) as ses:
    t = ses.get(Ticket, p6["id"])
    t.cree_le = utcnow() - timedelta(hours=49)
    ses.add(t)
    ses.commit()
s, n6 = mail("ZZCA-EXP-2", SUJET6, mel["bob"], tok_rw_a)
show("parent de plus de 48 h : le mail suivant ouvre un nouveau parent",
     s == 200 and n6["resultat"] == "cree" and n6["reference"] != p6["reference"], n6)
st, _ = ecrire_fenetre(72)
s, n7 = mail("ZZCA-EXP-3", SUJET6, mel["carol"], tok_rw_a)
show("fenetre portee a 72 h : le mail rejoint le PREMIER ticket ouvert de la campagne (le plus ancien, entre dans la fenetre)",
     s == 200 and etat(n7) == "regroupe" and n7["reference"] == p6["reference"], n7)
st, _ = ecrire_fenetre(0)
s, off = mail("ZZCA-EXP-4", SUJET6, mel["carol"], tok_rw_a)
show("fenetre remise a 0 : plus aucun regroupement", s == 200 and off["resultat"] == "cree", off)
ecrire_fenetre(48)

print("== 10. Droits ==")
corps = {"nature_code": "autre", "titre": SUJET, "canal": "email", "demandeur_email": mel["alice"]}
s, _ = j("PUT", "/v1/tickets/ZZCA-D-1", corps, tok_ro_a)
show("jeton lecture seule : 403", s == 403, s)
s, _ = j("PUT", "/v1/tickets/ZZCA-D-2", corps, tok_it)
show("jeton de session (informatique) refuse sur /v1 : 401", s == 401, s)
s, _ = j("PUT", "/v1/tickets/ZZCA-D-3", corps)
show("sans jeton : 401", s == 401, s)
s, x = mail("ZZCA-D-4", SUJET, mel["alice"], tok_rw_b)
show("jeton d'une autre entite : salarie hors perimetre traite comme un inconnu, jamais regroupe avec lui",
     s == 200 and x["resultat"] == "cree" and x["reference"] != ref, (s, x))
s, x = mail("ZZCA-C1-2", "RE : " + SUJET.upper(), mel["bob"], tok_rw_b)
show("rejeu d'un mail regroupe avec un jeton hors perimetre : 404 neutre (aucune fuite du parent)", s == 404, (s, x))
s, x = mail("ZZCA-D-6", SUJET, mel["bob"], tok_rw_a, extra={"extra_inconnu": 1})
show("champ inconnu : 422", s == 422, s)
s, x = j("GET", f"/v1/tickets/{ref}", token=tok_rw_b)
show("lecture du parent par un jeton hors perimetre : 404", s == 404, s)
s, pa = j("POST", f"/users/{users['alice']['id']}/compte-demandeur", {"mode": "mot_de_passe"}, tok_it)
show("compte salarie provisionne", s == 201 and pa.get("mot_de_passe_provisoire"), (s, pa))
la = login(pa["username"], pa["mot_de_passe_provisoire"])
s, ch = j("POST", "/auth/change-password",
          {"old_password": pa["mot_de_passe_provisoire"], "new_password": "NouveauMdpCampagne2026!"}, la["access_token"])
tok_sal = ch["access_token"]
s, lsal = j("GET", "/tickets", token=tok_sal)
mien = next((t for t in lsal["items"] if t["reference"] == ref), None)
show("salarie : voit le ticket parent de son mail, sans nb_mails ni empreinte",
     mien is not None and "nb_mails" not in mien and "empreinte" not in json.dumps(mien), mien)
s, _ = j("PUT", "/v1/tickets/ZZCA-D-5", corps, tok_sal)
show("salarie : /v1 refuse (401)", s == 401, s)
s, _ = j("PUT", "/parametres/tickets", {"cloture_auto_jours": 7, "campagne_fenetre_heures": 24}, tok_sal)
show("salarie : reglage de la fenetre refuse (404, portail)", s == 404, s)

print("== 11. Journal d'audit, anonymisation ==")
with _S(engine) as ses:
    lignes = ses.exec(_sel(AuditLog).where(AuditLog.action == "ticket_regroupement")).all()
    texte = " ".join((ligne.detail or "") + " " + (ligne.target or "") for ligne in lignes)
show("audit : entrees ticket_regroupement presentes", len(lignes) >= 30, len(lignes))
show("audit : ni adresse, ni objet, ni empreinte",
     DOMAINE not in texte and "Facture" not in texte and "zzca" not in texte.lower()
     and not any(len(m) == 64 for m in texte.split()), texte[:200])
with _S(engine) as ses:
    par = ses.get(Ticket, p["id"])
    show("avant purge : empreinte presente en base, 64 caracteres hexadecimaux, sans l'objet en clair",
         par.empreinte_campagne is not None and len(par.empreinte_campagne) == 64
         and all(ch in "0123456789abcdef" for ch in par.empreinte_campagne), par.empreinte_campagne)
    show("avant purge : quatre mails regroupes en base",
         len(ses.exec(_sel(TicketMailRegroupe).where(TicketMailRegroupe.ticket_id == p["id"])).all()) == 4)
    anonymiser_ticket(ses, par)
    ses.commit()
with _S(engine) as ses:
    par = ses.get(Ticket, p["id"])
    show("apres anonymisation : empreinte et titre effaces, compteur numerique conserve",
         par.empreinte_campagne is None and par.titre is None and par.nb_mails == 5, (par.empreinte_campagne, par.nb_mails))
    show("apres anonymisation : mails regroupes effaces",
         len(ses.exec(_sel(TicketMailRegroupe).where(TicketMailRegroupe.ticket_id == p["id"])).all()) == 0)
s, x = mail("ZZCA-C1-2", "RE : " + SUJET.upper(), mel["bob"], tok_rw_a)
show("apres anonymisation : un mail identique n'est plus regroupe (nouveau parent)",
     s == 200 and x["resultat"] == "cree", (s, x))

print("== 12. Cloture automatique et empreinte ==")
SUJET7 = "ZZ Mot de passe expire : renouvelez-le maintenant"
s, p7 = mail("ZZCA-CLO-1", SUJET7, mel["alice"], tok_rw_a)
with _S(engine) as ses:
    t = ses.get(Ticket, p7["id"])
    t.statut = "resolu"
    t.resolu_le = utcnow() - timedelta(days=400)
    ses.add(t)
    ses.commit()
    show("ticket resolu avec une empreinte residuelle (etat force en base)", t.empreinte_campagne is not None)
    from app.tickets import cloturer_tickets_resolus_echus
    cloturer_tickets_resolus_echus(ses)
with _S(engine) as ses:
    t = ses.get(Ticket, p7["id"])
    show("cloture automatique : ferme et empreinte effacee", t.statut == "ferme" and t.empreinte_campagne is None,
         (t.statut, t.empreinte_campagne))

poser_reglages_bruts(REGLAGES_INITIAUX)
show("reglages remis a leur etat initial en fin de script", lire_reglages_bruts() == REGLAGES_INITIAUX, lire_reglages_bruts())

print(f"\nBilan : {ok_count} PASS, {fail_count} FAIL")
sys.exit(1 if fail_count else 0)
