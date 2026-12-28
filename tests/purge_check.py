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

"""Purge RGPD : reglages, quarantaine des PDF, suppression apres le delai de grace, liste pour la GED, rappels.

Usage (moteur de stockage local) :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/purge_check.py

Cree des donnees marquees ZZPG (nettoyage : tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue.
"""
import atexit
import base64
import contextlib
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import timedelta

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
fails = 0


def signature_b64():
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (1000, 400), (0, 0, 0, 0))
    ImageDraw.Draw(img).line([(100, 300), (250, 110), (380, 300), (520, 130), (700, 290), (860, 150)],
                             fill=(17, 17, 17, 255), width=7)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


SIGN = {"consent": True, "signature_image": signature_b64(), "strokes": 4, "duration_ms": 1800}


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail) if detail else ""))


def call(method, path, body=None, token=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(B + path, data=json.dumps(body).encode() if body is not None else None, method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=90)
        return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


s, b = call("POST", "/auth/login", {"username": os.environ.get("TEST_ADMIN_USER", "admin"),
                                     "password": os.environ.get("TEST_ADMIN_PASSWORD", "")})
if s != 200:
    sys.exit("Connexion admin impossible")
T = json.loads(b)["access_token"]


def j(method, path, body=None):
    s, b = call(method, path, body, T)
    try:
        return s, json.loads(b)
    except ValueError:
        return s, b


from sqlalchemy import text  # noqa: E402
from sqlmodel import Session, select  # noqa: E402
from app import appsettings, filestore, mailer, purge, reminders  # noqa: E402
from app.db import engine  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.models import AuditAttente, PurgeDocument, Setting, Signature  # noqa: E402


@contextlib.contextmanager
def planificateur_en_pause():
    """Tient le verrou consultatif de `reminders.single_runner` pour empecher la boucle de fond de l'API d'intervenir."""
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as verrou:
        verrou.execute(text("SELECT pg_advisory_lock(:k)"), {"k": reminders.LOCK_KEY})
        try:
            yield verrou
        finally:
            verrou.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": reminders.LOCK_KEY})

n_user = [0]


def salarie_sorti(sortie="2019-01-01"):
    """Salarie avec remise et restitution signees (2 PDF), sorti a la date donnee. Retourne (user, [references des PDF])."""
    n_user[0] += 1
    n = n_user[0]
    s, u = j("POST", "/users", {"nom": "ZZPG", "prenom": f"Sorti{n}", "matricule": f"ZZPG{n}", "statut": "actif"})
    s, a = j("POST", "/assets", {"type": "PC", "marque": "ZZPG-HP", "numero_serie": f"ZZPG-SN{n}", "statut": "stock"})
    s, asg = j("POST", "/assignments", {"user_id": u["id"], "asset_ids": [a["id"]]})
    s, sg = j("POST", f"/assignments/{asg['id']}/sign", SIGN)
    j("POST", f"/lifecycle/depart/{u['id']}", {"date_sortie": sortie})
    s, rs = j("POST", "/lifecycle/restituer", {"user_id": u["id"], **SIGN})
    return u, [sg["ged_reference"], rs["ged_reference"]], [sg["empreinte_doc"], rs["empreinte_doc"]]


def existe(ref):
    try:
        filestore.read_document(ref)
        return True
    except filestore.StorageError:
        return False


def audit_rows():
    # Les traces de resultat de purge passent par audit_attente : attendre le versement avant de lire /audit.
    fin = time.monotonic() + 15
    while time.monotonic() < fin:
        with Session(engine) as ss:
            if ss.exec(select(AuditAttente.id)).first() is None:
                break
        time.sleep(0.25)
    s, rows = j("GET", "/audit?limit=500")
    return rows if isinstance(rows, list) else rows.get("items", [])


print("== Reglages (jamais codes en dur) ==")
s, r = j("GET", "/rgpd/retention")
REGLAGES_AVANT = r
REGLAGES_AVANT_PUT = {k: v for k, v in r.items() if k != "retention_reprise_audit_appliquee_mois"}
# Remis meme si la suite s'arrete sur une exception : la remise de fin de passage ne serait alors pas atteinte.
atexit.register(j, "PUT", "/rgpd/retention", REGLAGES_AVANT_PUT)
show("valeurs par defaut : 12 mois, 30 jours de grace, 24 mois tickets clos, 60 mois violations, 60 mois stats, 12 mois audit (installation neuve)",
     s == 200 and r == {"mois": 12, "delai_grace_jours": 30, "retention_tickets_clos_mois": 24,
                        "retention_violations_mois": 60, "retention_stats_tickets_mois": 60,
                        "retention_audit_mois": 12, "retention_reprise_audit_mois": 60,
                        "retention_reprise_audit_appliquee_mois": 60, "purge_audit_planifiee": False,
                        "purge_audit_heure": 3, "retention_vm_disparues_mois": 12,
                        "retention_demandes_poste_mois": 12}, r)
for body, name in (({"mois": -1}, "duree negative"), ({"mois": 241}, "duree trop longue"),
                   ({"mois": 12, "delai_grace_jours": 366}, "delai de grace trop long"), ({"mois": 12, "delai_grace_jours": -1}, "delai negatif"),
                   ({"mois": 12, "retention_tickets_clos_mois": 36, "retention_stats_tickets_mois": 24}, "stats inferieur a tickets clos"),
                   ({"mois": 12, "retention_vm_disparues_mois": 0}, "conservation VM nulle"),
                   ({"mois": 12, "retention_vm_disparues_mois": 121}, "conservation VM trop longue"),
                   ({"mois": 12, "retention_audit_mois": -1}, "audit negatif"),
                   ({"mois": 12, "retention_audit_mois": 1}, "audit 1 mois (< 6)"),
                   ({"mois": 12, "retention_audit_mois": 5}, "audit 5 mois (< 6)"),
                   ({"mois": 12, "retention_audit_mois": 121}, "audit 121 mois (> 120)"),
                   *(({"mois": 12, "retention_reprise_audit_mois": v}, f"trace de reprise {v}") for v in (0, -1, 11, 121, "texte"))):
    s, _ = j("PUT", "/rgpd/retention", body)
    show(f"{name} refusee (422)", s == 422, f"HTTP {s}")
s, r = j("PUT", "/rgpd/retention", {"mois": 18, "delai_grace_jours": 7})
show("duree et delai de grace modifiables",
     s == 200 and r == {"mois": 18, "delai_grace_jours": 7, "retention_tickets_clos_mois": 24,
                        "retention_violations_mois": 60, "retention_stats_tickets_mois": 60,
                        "retention_audit_mois": 12, "retention_reprise_audit_mois": 60,
                        "retention_reprise_audit_appliquee_mois": 60, "purge_audit_planifiee": False,
                        "purge_audit_heure": 3, "retention_vm_disparues_mois": 12,
                        "retention_demandes_poste_mois": 12}, r)
s, r = j("PUT", "/rgpd/retention", {"mois": 36})
show("le delai de grace est conserve si on ne l'envoie pas",
     r == {"mois": 36, "delai_grace_jours": 7, "retention_tickets_clos_mois": 24,
           "retention_violations_mois": 60, "retention_stats_tickets_mois": 60,
           "retention_audit_mois": 12, "retention_reprise_audit_mois": 60,
           "retention_reprise_audit_appliquee_mois": 60, "purge_audit_planifiee": False,
           "purge_audit_heure": 3, "retention_vm_disparues_mois": 12,
           "retention_demandes_poste_mois": 12}, r)
s_409, r_409 = j("PUT", "/rgpd/retention", {"mois": 36, "delai_grace_jours": 7, "purge_audit_planifiee": True})
s_lu, r_lu = j("GET", "/rgpd/retention")
show("activation de la purge planifiee sans confirmation refusee (409) et reglage inchange",
     s_409 == 409 and isinstance(r_409, dict) and r_409.get("code") == "baisse_conservation_confirmation_requise"
     and s_lu == 200 and r_lu.get("purge_audit_planifiee") is False, (s_409, r_409, s_lu, r_lu))
s, r = j("PUT", "/rgpd/retention", {
    "mois": 36, "delai_grace_jours": 7, "purge_audit_planifiee": True,
    "retention_audit_mois_actuelle": r_lu["retention_audit_mois"],
    "retention_reprise_audit_mois_actuelle": r_lu["retention_reprise_audit_mois"],
})
show("purge planifiee activable par l'informatique", s == 200 and r.get("purge_audit_planifiee") is True, r)
s, r = j("PUT", "/rgpd/retention", {"mois": 36, "delai_grace_jours": 7, "purge_audit_planifiee": False})
show("purge planifiee desactivable et desactivee par defaut", s == 200 and r.get("purge_audit_planifiee") is False, r)
s, r = j("PUT", "/rgpd/retention", {"mois": 36, "retention_reprise_audit_mois": 24})
show("duree de la trace de reprise modifiable et journalisee", s == 200 and r.get("retention_reprise_audit_mois") == 24
     and any("trace de reprise 60 -> 24 mois" in (x.get("detail") or "") for x in audit_rows()), r)
show("les changements de reglage sont journalises", any(x.get("action") == "rgpd_retention" for x in audit_rows()))

print("== Reglage de sortie illisible : lecture et purge ne purgent pas trop tot ==")
with Session(engine) as ss:
    _ligne_sortie = ss.get(Setting, purge.RETENTION_KEY)
    RETENTION_AVANT = _ligne_sortie.value if _ligne_sortie is not None else None
sortie_13_mois = purge.add_months(jour_local(), -13).isoformat()
user_ill, _refs_ill, _hash_ill = salarie_sorti(sortie_13_mois)
for brut, label in (("\u00b2", "exposant"), ("9" * 40, "40 chiffres")):
    try:
        with Session(engine) as ss:
            appsettings.put(ss, purge.RETENTION_KEY, brut)
            ss.commit()
        s_page, page = j("GET", "/rgpd/retention")
        s_pv, pv = j("GET", "/rgpd/purge-preview")
        candidats = {c.get("id") for c in pv.get("candidats", [])} if isinstance(pv, dict) else set()
        show(f"reglage sortie illisible ({label}) : page RGPD et apercu en 200, salarie sorti depuis 13 mois non candidat",
             s_page == 200 and s_pv == 200 and user_ill["id"] not in candidats,
             (s_page, s_pv, page if s_page != 200 else ""))
        s_purge, reponse_purge = j("POST", "/rgpd/purge", {"ids": [user_ill["id"]]})
        s_user, _ = j("GET", f"/users/{user_ill['id']}")
        show(f"reglage sortie illisible ({label}) : salarie sorti depuis 13 mois non purge",
             s_purge == 200 and isinstance(reponse_purge, dict) and reponse_purge.get("count") == 0 and s_user == 200,
             (s_purge, reponse_purge, s_user))
    finally:
        with Session(engine) as ss:
            ligne = ss.get(Setting, purge.RETENTION_KEY)
            if RETENTION_AVANT is None:
                if ligne is not None:
                    ss.delete(ligne)
            else:
                if ligne is None:
                    ligne = Setting(key=purge.RETENTION_KEY, value=RETENTION_AVANT)
                else:
                    ligne.value = RETENTION_AVANT
                ss.add(ligne)
            ss.commit()
with Session(engine) as ss:
    remise = appsettings.get(ss, purge.RETENTION_KEY)
show("reglage de sortie remis a sa valeur d'origine", remise == RETENTION_AVANT, (remise, RETENTION_AVANT))

print("== Previsualisation et purge selective ==")
user_a, refs_a, hash_a = salarie_sorti("2019-01-01")
user_b, refs_b, hash_b = salarie_sorti(jour_local().isoformat())
s, pv = j("GET", "/rgpd/purge-preview")
ids = {c["id"] for c in pv["candidats"]}
show("le salarie ancien est candidat, le recent non", user_a["id"] in ids and user_b["id"] not in ids)
show("la previsualisation annonce le delai de grace", pv.get("delai_grace_jours") == 7, pv.get("delai_grace_jours"))
s, r = j("POST", "/rgpd/purge", {"ids": []})
show("ids vide : personne n'est purge", s == 200 and r["count"] == 0, r)
s, got = j("GET", f"/users/{user_a['id']}")
show("le salarie est toujours la", s == 200)

print("== Purge : base supprimee, PDF en quarantaine ==")
show("avant la purge, les PDF sont a leur place", all(existe(x) for x in refs_a))
s, r = j("POST", "/rgpd/purge", {"ids": [user_a["id"]]})
show("purge du salarie ancien", s == 200 and r["count"] == 1 and r["documents"] == 2 and r["deplaces"] == 2, r)
s, got = j("GET", f"/users/{user_a['id']}")
show("salarie supprime de la base", s == 404)
show("les PDF ne sont plus a l'emplacement d'origine", not any(existe(x) for x in refs_a))
quar = ["local:" + filestore.QUARANTAINE + "/" + x.partition(":")[2] for x in refs_a]
show("les PDF sont dans le dossier A_PURGER, intacts", all(existe(x) for x in quar)
     and [filestore.sha256_hex(filestore.read_document(x)) for x in quar] == hash_a)
s, d = j("GET", "/rgpd/documents")
mine = [x for x in d["documents"] if x["statut"] == "quarantaine"]
show("deux documents suivis en quarantaine", len(mine) == 2, len(mine))
show("echeance = aujourd'hui + delai de grace", all(x["echeance"] == str(jour_local() + timedelta(days=7)) and not x["echu"] for x in mine))
show("l'empreinte du PDF est conservee", sorted(x["empreinte"] for x in mine) == sorted(hash_a))
with Session(engine) as ss:
    show("plus aucune signature du salarie en base", not ss.exec(select(Signature).where(Signature.ged_reference.in_(refs_a))).all())
rows = audit_rows()
blob = json.dumps([x for x in rows if str(x.get("action", "")).startswith("rgpd")])
show("le journal de purge ne contient ni nom ni matricule", "ZZPG" not in blob and "Sorti" not in blob)
show("la purge est journalisee", any(x.get("action") == "rgpd_purge" for x in rows))
s, st = j("GET", "/rgpd/etat")
show("l'etat compte 2 documents en quarantaine, aucun echu", st["quarantaine"] == 2 and st["quarantaine_echus"] == 0, st)

print("== Suppression definitive apres le delai de grace ==")
s, r = j("POST", "/rgpd/quarantaine/supprimer", {})
show("avant l'echeance rien n'est supprime", s == 200 and r["supprimes"] == 0 and r["non_echus"] == 2, r)
show("les PDF sont toujours en quarantaine", all(existe(x) for x in quar))
with Session(engine) as ss:
    for dd in ss.exec(select(PurgeDocument)).all():
        dd.echeance = jour_local() - timedelta(days=1)
        ss.add(dd)
    ss.commit()
s, st = j("GET", "/rgpd/etat")
show("les documents sont maintenant echus", st["quarantaine_echus"] == 2, st)
s, r = j("POST", "/rgpd/quarantaine/supprimer", {})
show("suppression definitive des 2 PDF", s == 200 and r["supprimes"] == 2 and r["echecs"] == 0, r)
show("les PDF ont disparu du partage", not any(existe(x) for x in quar))
s, d = j("GET", "/rgpd/documents")
show("plus aucun document suivi", d["documents"] == [])
rows = audit_rows()
proofs = {x.get("target") for x in rows if x.get("action") == "rgpd_document_supprime"}
show("le journal garde l'empreinte SHA-256 des PDF supprimes", set(hash_a) <= proofs)

print("== Restauration pendant le delai de grace ==")
user_c, refs_c, hash_c = salarie_sorti("2019-01-01")
j("POST", "/rgpd/purge", {"ids": [user_c["id"]]})
s, d = j("GET", "/rgpd/documents")
ids_c = [x["id"] for x in d["documents"] if x["statut"] == "quarantaine"]
s, r = j("POST", "/rgpd/quarantaine/restaurer", {"ids": ids_c})
show("restauration des PDF", s == 200 and r["restaures"] == 2 and r["echecs"] == 0, r)
show("les PDF sont revenus a leur emplacement d'origine", all(existe(x) for x in refs_c))
s, d = j("GET", "/rgpd/documents")
show("plus de suivi apres restauration", d["documents"] == [])

print("== PDF absent ou partage indisponible ==")
with Session(engine) as ss:
    ss.add(PurgeDocument(reference="local:ZZPG/absent.pdf", moteur="local", statut="a_deplacer", empreinte="e" * 64, echeance=jour_local()))
    ss.add(PurgeDocument(reference="smb:ZZPG/indisponible.pdf", moteur="smb", statut="a_deplacer", empreinte="f" * 64, echeance=jour_local()))
    ss.commit()
s, r = j("POST", "/rgpd/purge", {"ids": []})
s, d = j("GET", "/rgpd/documents")
left = [x for x in d["documents"] if x["statut"] == "a_deplacer"]
show("un PDF deja absent n'est plus suivi", not any("absent.pdf" in x["reference"] for x in d["documents"]))
show("un PDF dont le partage est indisponible reste a reessayer", len(left) == 1 and "indisponible" in left[0]["reference"] and r["en_attente"] == 1, r)

print("== Documents de la GED (SharePoint, DocuWare) ==")
user_e, refs_e, hash_e = salarie_sorti("2019-01-01")
with Session(engine) as ss:
    for k, ref in enumerate(refs_e):
        sig = ss.exec(select(Signature).where(Signature.ged_reference == ref)).first()
        sig.ged_reference = f"docuware:ZZPG{k}/2019/ZZPG_{k}.pdf"
        ss.add(sig)
    ss.commit()
s, r = j("POST", "/rgpd/purge", {"ids": [user_e["id"]]})
show("la purge ne deplace pas les documents de la GED", s == 200 and r["documents"] == 2 and r["deplaces"] == 0, r)
s, d = j("GET", "/rgpd/documents")
ged = [x for x in d["documents"] if x["statut"] == "ged_a_supprimer"]
show("deux documents listes pour l'equipe de la GED", len(ged) == 2 and all(x["moteur"] == "docuware" for x in ged), len(ged))
s, st = j("GET", "/rgpd/etat")
show("l'etat compte les documents de la GED", st["ged"] == 2, st)
s, r = j("POST", "/rgpd/quarantaine/supprimer", {})
show("la suppression de la quarantaine ne touche pas la GED", r["supprimes"] == 0 and len([x for x in j("GET", "/rgpd/documents")[1]["documents"] if x["statut"] == "ged_a_supprimer"]) == 2, r)

print("== Rappels par e-mail ==")
user_f, refs_f, hash_f = salarie_sorti("2019-01-01")
with Session(engine) as ss:
    cfg = mailer.load_config(ss)
    show("le rappel de purge est actif par defaut, relance chaque semaine", cfg.purge is True and cfg.purge_sem == 1, (cfg.purge, cfg.purge_sem))
    with Session(engine) as s2:
        for dd in s2.exec(select(PurgeDocument).where(PurgeDocument.statut == "ged_a_supprimer")).all():
            dd.echeance = jour_local() - timedelta(days=1)
            s2.add(dd)
        s2.commit()
    items = reminders.collect(ss, cfg, jour_local())["purge"]
    texte = " | ".join(x["ligne"] for x in items)
    show("rappel : salarie a purger", any(x["cle"] == "purge:candidats" for x in items), texte)
    show("rappel : documents de la GED echus", any(x["cle"] == "purge:ged" for x in items), texte)
    show("rappel : partage indisponible", any(x["cle"] == "purge:deplacement" for x in items), texte)
    show("le rappel ne contient ni nom ni matricule", "ZZPG" not in texte and "Sorti" not in texte)
    cfg.purge = False
    show("rappel desactivable", reminders.collect(ss, cfg, jour_local())["purge"] == [])
s, mc = j("GET", "/mail/config")
show("reglage du rappel visible dans la configuration des e-mails", mc["config"].get("purge") is True and mc["config"].get("purge_sem") == 1, mc.get("config", {}).get("purge"))

print("== Purge d'un salarie qui a eu un echange de materiel ==")
n_user[0] += 1
ne = n_user[0]
s, ue = j("POST", "/users", {"nom": "ZZPG", "prenom": f"Echange{ne}", "matricule": f"ZZPG{ne}", "statut": "actif"})
s, a_old = j("POST", "/assets", {"type": "PC", "marque": "ZZPG-HP", "numero_serie": f"ZZPG-EO{ne}", "statut": "stock"})
s, a_new = j("POST", "/assets", {"type": "PC", "marque": "ZZPG-HP", "numero_serie": f"ZZPG-EN{ne}", "statut": "stock"})
s, asg = j("POST", "/assignments", {"user_id": ue["id"], "asset_ids": [a_old["id"]]})
s, sg = j("POST", f"/assignments/{asg['id']}/sign", SIGN)
s, ex = j("POST", "/assignments/echange", {"user_id": ue["id"], "nouveaux_ids": [a_new["id"]],
                                           "anciens": [{"asset_id": a_old["id"], "destination": "rendu"}], **SIGN})
show("echange accepte", s == 201, ex)
j("POST", f"/lifecycle/depart/{ue['id']}", {"date_sortie": "2019-01-01"})
s, rs = j("POST", "/lifecycle/restituer", {"user_id": ue["id"], **SIGN})
show("restitution du materiel restant", s == 201, rs)
s, r = j("POST", "/rgpd/purge", {"ids": [ue["id"]]})
show("purge du salarie : remise, echange et restitution (3 documents)", s == 200 and r["count"] == 1 and r["documents"] == 3, r)
s, got = j("GET", f"/users/{ue['id']}")
show("salarie supprime malgre les liens d'echange", s == 404)
from app.models import EchangeRetour  # noqa: E402
with Session(engine) as ss:
    show("plus aucun retour d'echange en base", not ss.exec(select(EchangeRetour).where(EchangeRetour.asset_id == a_old["id"])).all())


print("== Purge d'un salarie qui a un lien vers un systeme externe ==")
ul, _refs, _emp = salarie_sorti()
n_user[0] += 1
s, al = j("POST", "/assets", {"type": "PC", "marque": "ZZPG-HP", "numero_serie": f"ZZPG-LN{n_user[0]}", "statut": "stock"})
from app.models import ExternalLink  # noqa: E402
with Session(engine) as ss:
    ss.add(ExternalLink(systeme="zzpg", objet="user", kikan_id=ul["id"], externe_id=f"ZZPG-EXT-U{ul['id']}"))
    ss.add(ExternalLink(systeme="zzpg", objet="asset", kikan_id=al["id"], externe_id=f"ZZPG-EXT-A{al['id']}"))
    ss.commit()
s, r = j("POST", "/rgpd/purge", {"ids": [ul["id"]]})
show("purge du salarie lie a un systeme externe", s == 200 and r["count"] == 1, r)
with Session(engine) as ss:
    show("lien externe du salarie supprime avec lui",
         not ss.exec(select(ExternalLink).where(ExternalLink.objet == "user", ExternalLink.kikan_id == ul["id"])).all())
    show("lien externe du materiel conserve (le materiel n'est pas personnel)",
         len(ss.exec(select(ExternalLink).where(ExternalLink.objet == "asset", ExternalLink.kikan_id == al["id"])).all()) == 1)

print("== Conservation et purge manuelle du journal d'audit ==")
from datetime import datetime  # noqa: E402
from app import audit_chaine, purge as purge_mod  # noqa: E402
from app.auth import hash_password  # noqa: E402
from app.models import Account, AuditLog, Role, utcnow  # noqa: E402

# 1. Droits d'acces : anonyme (401), rh / lecture / demandeur (403). Le demandeur de test garde son mot de passe provisoire
# (jamais change) : sa 403 est celle du mot de passe provisoire, pas du portail (404 hors liste blanche, voir portail_demandeur_check).
s_anon, _ = call("POST", "/rgpd/purge-audit", {})
show("anonyme : POST /rgpd/purge-audit -> 401", s_anon == 401, f"HTTP {s_anon}")
s_anon_r, _ = call("PUT", "/rgpd/retention", {"mois": 36, "retention_audit_mois": 12})
show("anonyme : PUT /rgpd/retention -> 401", s_anon_r == 401, f"HTTP {s_anon_r}")

tmp_pw = "ZzPgAuditTest!2026"
tmp_users = [("zzpg_rh", Role.rh), ("zzpg_lect", Role.lecture)]
tmp_ids = []
dem_user_id = None
old_id = None
recent_id = None
try:
    with Session(engine) as ss:
        for uname, role in tmp_users:
            acc = Account(username=uname, role=role, actif=True, hashed_password=hash_password(tmp_pw), must_change_password=False)
            ss.add(acc)
        ss.commit()
        for uname, _ in tmp_users:
            acc = ss.exec(select(Account).where(Account.username == uname)).first()
            if acc:
                tmp_ids.append(acc.id)
    s_du, u_dem = j("POST", "/users", {"nom": "ZZPG", "prenom": "DemandeurAudit", "matricule": "ZZPG-DEM-AUD", "statut": "actif"})
    dem_user_id = u_dem["id"] if s_du in (200, 201) else None
    s_dp, p_dem = j("POST", f"/users/{dem_user_id}/compte-demandeur", {"mode": "mot_de_passe"})
    if s_dp == 201 and p_dem.get("account_id"):
        tmp_ids.append(p_dem["account_id"])
    role_creds = [(uname, tmp_pw, role.value) for uname, role in tmp_users]
    if s_dp == 201:
        role_creds.append((p_dem["username"], p_dem["mot_de_passe_provisoire"], "demandeur"))
    else:
        show("demandeur : provisionnement de test", False, f"HTTP {s_dp}")
    reglages_avant = j("GET", "/rgpd/retention")
    for uname, pw, rlabel in role_creds:
        sl, bl = call("POST", "/auth/login", {"username": uname, "password": pw})
        tok_r = json.loads(bl)["access_token"] if sl == 200 else None
        show(f"{rlabel} : connexion de test", sl == 200 and bool(tok_r), f"HTTP {sl}")
        st_pa, _ = call("POST", "/rgpd/purge-audit", {}, tok_r)
        show(f"{rlabel} : POST /rgpd/purge-audit -> 403", st_pa == 403, f"HTTP {st_pa}")
        st_rt, _ = call("PUT", "/rgpd/retention", {"mois": 36, "retention_audit_mois": 12, "retention_reprise_audit_mois": 12}, tok_r)
        show(f"{rlabel} : PUT /rgpd/retention -> 403, rien de modifie",
             st_rt == 403 and j("GET", "/rgpd/retention") == reglages_avant, f"HTTP {st_rt}")
        st_ep, _ = call("GET", "/rgpd/purge-audit/etat", None, tok_r)
        if rlabel == "demandeur":
            # Compte demandeur encore en mot de passe provisoire : le refus global 403 s'applique avant le 404 de role.
            show("demandeur : GET /rgpd/purge-audit/etat -> 403 (mot de passe provisoire) ou 404", st_ep in (403, 404),
                 f"HTTP {st_ep}")
        else:
            show(f"{rlabel} : GET /rgpd/purge-audit/etat -> 404", st_ep == 404, f"HTTP {st_ep}")

    # 2. 0 = illimitee -> apercu null et POST /rgpd/purge-audit -> 409
    s, _ = j("PUT", "/rgpd/retention", {"mois": 36, "retention_audit_mois": 0})
    show("conservation audit illimitee (0) choisie par l'informatique", s == 200, f"HTTP {s}")
    s, pv0 = j("GET", "/rgpd/purge-preview")
    show("apercu avec conservation audit 0 : audit_count=0 et audit_date_limite=None",
         s == 200 and pv0.get("retention_audit_mois") == 0 and pv0.get("audit_count") == 0 and pv0.get("audit_date_limite") is None, pv0)
    s409, _ = j("POST", "/rgpd/purge-audit", {})
    show("purge audit refusee (409) quand retention_audit_mois = 0", s409 == 409, f"HTTP {s409}")

    # 3. Bornes valides : 6, 120, 0
    for val in (6, 120, 0):
        sv, rv = j("PUT", "/rgpd/retention", {"mois": 36, "retention_audit_mois": val})
        show(f"retention_audit_mois={val} acceptee (200)", sv == 200 and rv.get("retention_audit_mois") == val, rv)

    # 4. Apercu + purge selective (ancienne supprimee, recente conservee, audit_purge tracee)
    now_u = utcnow()
    old_date = purge_mod.add_months(now_u.date(), -10)
    old_ts = datetime(old_date.year, old_date.month, old_date.day, 12, 0, 0)
    recent_ts = now_u - timedelta(days=1)
    with Session(engine) as ss:
        # Entree anterieure a la chaine : identifiant plus petit que celui de l'origine.
        id_anterieur = min(ss.exec(select(AuditLog.id)).all()) - 1
        row_old = AuditLog(id=id_anterieur, ts=old_ts, actor="zzpg_actor", action="zzpg_old_entry", detail="ZZPG-OLD")
        row_intruse = AuditLog(ts=old_ts, actor="zzpg_actor", action="zzpg_sans_rang", detail="ZZPG-SANS-RANG")
        ss.add(row_intruse)
        ss.add(row_old)
        row_rec = audit_chaine.ecrire_entree(ss, "zzpg_actor", "zzpg_recent_entry", detail="ZZPG-RECENT", ts=recent_ts)
        ss.commit()
        ss.refresh(row_old)
        ss.refresh(row_rec)
        old_id, recent_id, intruse_id = row_old.id, row_rec.id, row_intruse.id

    s, _ = j("PUT", "/rgpd/retention", {"mois": 36, "retention_audit_mois": 6})
    show("reglage retention_audit_mois=6 enregistre", s == 200, f"HTTP {s}")
    expected_limit = purge_mod.add_months(utcnow().date(), -6).isoformat()
    s, pv6 = j("GET", "/rgpd/purge-preview")
    show("apercu audit avec 6 mois : audit_count >= 1 et date limite UTC",
         s == 200 and pv6.get("retention_audit_mois") == 6 and pv6.get("audit_count", 0) >= 1 and pv6.get("audit_date_limite") == expected_limit,
         (pv6.get("audit_count"), pv6.get("audit_date_limite"), expected_limit))

    s, res_pa = j("POST", "/rgpd/purge-audit", {})
    with Session(engine) as ss:
        show("entree sans rang apres le debut de la chaine : purge suspendue, rien de supprime (trace de rupture)",
             s == 200 and res_pa.get("supprimees") == 0 and res_pa.get("raison_suspension_chaine") == "ligne_sans_rang"
             and ss.get(AuditLog, intruse_id) is not None and ss.get(AuditLog, old_id) is not None, res_pa)
        ss.delete(ss.get(AuditLog, intruse_id))
        ss.commit()
    s, res_pa = j("POST", "/rgpd/purge-audit", {})
    show("POST /rgpd/purge-audit supprime les entrees anciennes",
         s == 200 and res_pa.get("supprimees", 0) >= 1 and res_pa.get("date_limite") == expected_limit and res_pa.get("retention_audit_mois") == 6,
         res_pa)
    with Session(engine) as ss:
        show("entree ancienne supprimee en base", ss.get(AuditLog, old_id) is None)
        show("entree recente conservee en base", ss.get(AuditLog, recent_id) is not None)
        ap_rows = ss.exec(select(AuditLog).where(AuditLog.action == "audit_purge").order_by(AuditLog.id.desc())).all()
        show("entree audit_purge presente dans la meme transaction, sans donnee personnelle",
             bool(ap_rows) and expected_limit in (ap_rows[0].detail or "") and "ZZPG" not in (ap_rows[0].detail or ""),
             ap_rows[0].detail if ap_rows else None)
        show("purge manuelle : acteur administrateur demandeur conserve",
             bool(ap_rows) and ap_rows[0].actor == os.environ.get("TEST_ADMIN_USER", "admin"),
             ap_rows[0].actor if ap_rows else None)
    s_ep, etat_pa = j("GET", "/rgpd/purge-audit/etat")
    d_pa = (etat_pa or {}).get("derniere_execution") or {}
    show("etat de la purge : derniere execution manuelle sans donnee personnelle",
         s_ep == 200 and d_pa.get("mode") == "manuelle" and d_pa.get("lignes_purgees", 0) >= 1
         and d_pa.get("issue") in ("ok", "limitee", "suspendue")
         and "ZZPG" not in json.dumps(etat_pa) and os.environ.get("TEST_ADMIN_USER", "admin") not in json.dumps(etat_pa),
         etat_pa)

    # 5. Purge periodique des fichiers de charte orphelins (> 24 h) via reminders.tick()
    print("\n--- Purge des fichiers de charte orphelins (> 24 h) ---")
    from datetime import timezone  # noqa: E402
    from app import filestore as fs_mod, reminders as reminders_mod  # noqa: E402
    from app.models import Policy as PolicyModel  # noqa: E402

    local_fs = fs_mod.get_backend("local")
    pol_ref_id = None
    keys_charte_test = (
        "chartes/999901/charte.pdf",
        "chartes/999902/charte.pdf",
        "chartes/999903/charte.pdf",
        "chartes/999903/origine.docx",
    )
    try:
        with planificateur_en_pause() as verrou_planif:
            ts_vieux = (utcnow() - timedelta(hours=25)).replace(tzinfo=timezone.utc).timestamp()
            ts_recent = (utcnow() - timedelta(hours=1)).replace(tzinfo=timezone.utc).timestamp()
            for k, data, ts_val in (
                ("chartes/999901/charte.pdf", b"%PDF-zzpg-orphan-old", ts_vieux),
                ("chartes/999902/charte.pdf", b"%PDF-zzpg-orphan-recent", ts_recent),
                ("chartes/999903/charte.pdf", b"%PDF-zzpg-ref-pdf", ts_vieux),
                ("chartes/999903/origine.docx", b"PK-zzpg-ref-src", ts_vieux),
            ):
                local_fs.write(k, data)
                p_disk = local_fs._path(k)
                os.utime(p_disk, (ts_val, ts_val))

            with Session(engine) as ss:
                pol_ref = PolicyModel(
                    version="ZZPG-REF",
                    titre="ZZPG Charte Referencee",
                    statut="archivee",
                    fichier_ref="local:chartes/999903/charte.pdf",
                    source_ref="local:chartes/999903/origine.docx",
                )
                ss.add(pol_ref)
                ss.commit()
                ss.refresh(pol_ref)
                pol_ref_id = pol_ref.id

            verrou_planif.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": reminders.LOCK_KEY})
            try:
                reminders_mod.tick()
            finally:
                verrou_planif.execute(text("SELECT pg_advisory_lock(:k)"), {"k": reminders.LOCK_KEY})

            show("charte orpheline (> 24 h) supprimee par la purge periodique",
                 not os.path.exists(local_fs._path("chartes/999901/charte.pdf"))
                 and not os.path.exists(os.path.dirname(local_fs._path("chartes/999901/charte.pdf"))))
            show("charte orpheline recente (<= 24 h) conservee",
                 os.path.exists(local_fs._path("chartes/999902/charte.pdf")))
            show("fichiers de charte references (fichier_ref et source_ref) conserves meme > 24 h",
                 os.path.exists(local_fs._path("chartes/999903/charte.pdf"))
                 and os.path.exists(local_fs._path("chartes/999903/origine.docx")))
            with Session(engine) as ss:
                pco = ss.exec(select(AuditLog).where(AuditLog.action == "purge_chartes_orphelines").order_by(AuditLog.id.desc())).first()
                show("audit purge_chartes_orphelines present et sans chemin ni donnee personnelle",
                     pco is not None and "fichier(s)" in (pco.detail or "") and "999901" not in (pco.detail or ""),
                     pco.detail if pco else None)

            from app import purge as purge_mod  # noqa: E402
            purge_origine = purge_mod.purger_chartes_orphelines
            appels_echec = []

            def _purge_en_echec(*_a, **_kw):
                appels_echec.append(1)
                raise RuntimeError("ZZPG echec simule")

            purge_mod.purger_chartes_orphelines = _purge_en_echec
            try:
                verrou_planif.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": reminders.LOCK_KEY})
                try:
                    reminders_mod.tick()
                finally:
                    verrou_planif.execute(text("SELECT pg_advisory_lock(:k)"), {"k": reminders.LOCK_KEY})
                tick_ok = True
            except Exception as exc:  # noqa: BLE001
                tick_ok = repr(exc)
            finally:
                purge_mod.purger_chartes_orphelines = purge_origine
            show("un echec de la purge des chartes orphelines ne casse pas reminders.tick",
                 tick_ok is True and bool(appels_echec), (tick_ok, len(appels_echec)))
    finally:
        for k in keys_charte_test:
            try:
                local_fs.delete(k)
            except Exception:
                pass
        fs_mod.nettoyer_dossiers_vides("chartes/")
        if pol_ref_id:
            with Session(engine) as ss:
                pr = ss.get(PolicyModel, pol_ref_id)
                if pr:
                    ss.delete(pr)
                    ss.commit()
finally:
    j("PUT", "/rgpd/retention", {"mois": 36, "retention_audit_mois": 0})
    from app.models import User as UserModel  # noqa: E402
    with Session(engine) as ss:
        for aid in tmp_ids:
            acc = ss.get(Account, aid)
            if acc:
                ss.delete(acc)
        if dem_user_id:
            acc_d = ss.exec(select(Account).where(Account.user_id == dem_user_id)).first()
            if acc_d:
                ss.delete(acc_d)
            ss.flush()
            ud = ss.get(UserModel, dem_user_id)
            if ud:
                ss.delete(ud)
        for lid in (old_id, intruse_id):  # l'entree recente est chainee : la supprimer romprait la chaine
            if lid:
                row = ss.get(AuditLog, lid)
                if row:
                    ss.delete(row)
        ss.commit()

print("== Purge EDR : concurrence PostgreSQL (SKIP LOCKED) et plafond par passage ==")
import threading  # noqa: E402
from app import edr_socle  # noqa: E402
from app.models import EdrMachine, EdrMachineCve, EdrMachineLogiciel, EdrSource  # noqa: E402

edr_source_id = None
try:
    maintenant_edr = utcnow()
    disparue_ancienne = maintenant_edr - timedelta(days=45)
    with Session(engine) as ss:
        src_edr = EdrSource(nom="ZZ-TEST-EDR-CONC", mode="csv")
        ss.add(src_edr)
        ss.flush()
        edr_source_id = src_edr.id
        m_tenue = EdrMachine(
            source_id=edr_source_id,
            id_edr="ZZ-TEST-EDR-M1",
            nom_hote="ZZ-TEST-HOST-1",
            derniere_vue_le=disparue_ancienne,
            disparue_le=disparue_ancienne,
        )
        m_libre = EdrMachine(
            source_id=edr_source_id,
            id_edr="ZZ-TEST-EDR-M2",
            nom_hote="ZZ-TEST-HOST-2",
            derniere_vue_le=disparue_ancienne,
            disparue_le=disparue_ancienne,
        )
        ss.add(m_tenue)
        ss.add(m_libre)
        ss.flush()
        m_tenue_id, m_libre_id = m_tenue.id, m_libre.id
        ss.add(EdrMachineCve(machine_id=m_tenue_id, cve_id="CVE-2026-99001"))
        ss.add(EdrMachineLogiciel(machine_id=m_tenue_id, editeur="ZZ-TEST", produit="ZZ-TEST-APP-1", version="1.0"))
        ss.add(EdrMachineCve(machine_id=m_libre_id, cve_id="CVE-2026-99002"))
        ss.add(EdrMachineLogiciel(machine_id=m_libre_id, editeur="ZZ-TEST", produit="ZZ-TEST-APP-2", version="2.0"))
        ss.commit()

    # Transaction concurrente T1 : verrouille m_tenue et remet disparue_le a None sans commiter encore.
    resultat_purge = {"count": None, "err": None, "duree": None}

    def _lancer_purge_edr():
        t0 = time.monotonic()
        try:
            with Session(engine) as s_purge:
                resultat_purge["count"] = edr_socle.purger_disparues(s_purge, maintenant_edr)
        except Exception as exc:  # noqa: BLE001
            resultat_purge["err"] = repr(exc)
        finally:
            resultat_purge["duree"] = time.monotonic() - t0

    with Session(engine) as s_conc:
        ligne_tenue = s_conc.exec(
            select(EdrMachine).where(EdrMachine.id == m_tenue_id).with_for_update()
        ).one()
        ligne_tenue.disparue_le = None
        s_conc.add(ligne_tenue)
        s_conc.flush()

        th_purge = threading.Thread(target=_lancer_purge_edr, daemon=True)
        th_purge.start()
        th_purge.join(timeout=2.0)
        sans_attente = not th_purge.is_alive()

        # Commit T1 : m_tenue revient active ; si le thread etait bloque sans SKIP LOCKED, il se debloque ici.
        s_conc.commit()
        if not sans_attente:
            th_purge.join(timeout=5.0)

    show("purge EDR concurrente : termine sans attente (FOR UPDATE SKIP LOCKED) et ne purge que la machine libre",
         sans_attente and resultat_purge["err"] is None and resultat_purge["count"] == 1,
         (sans_attente, resultat_purge))

    with Session(engine) as ss:
        m1_apres = ss.get(EdrMachine, m_tenue_id)
        m2_apres = ss.get(EdrMachine, m_libre_id)
        cves_m1 = ss.exec(select(EdrMachineCve).where(EdrMachineCve.machine_id == m_tenue_id)).all()
        logs_m1 = ss.exec(select(EdrMachineLogiciel).where(EdrMachineLogiciel.machine_id == m_tenue_id)).all()
        cves_m2 = ss.exec(select(EdrMachineCve).where(EdrMachineCve.machine_id == m_libre_id)).all()
        logs_m2 = ss.exec(select(EdrMachineLogiciel).where(EdrMachineLogiciel.machine_id == m_libre_id)).all()
        show("purge EDR concurrente : machine tenue et ses CVE/logiciels conserves avec disparue_le=None",
             m1_apres is not None and m1_apres.disparue_le is None and len(cves_m1) == 1 and len(logs_m1) == 1,
             (m1_apres is not None, m1_apres.disparue_le if m1_apres else None, len(cves_m1), len(logs_m1)))
        show("purge EDR concurrente : machine libre et ses CVE/logiciels supprimes",
             m2_apres is None and len(cves_m2) == 0 and len(logs_m2) == 0,
             (m2_apres is None, len(cves_m2), len(logs_m2)))

    # Verification du plafond par passage (PURGE_LOT_MAX) et de l'ordre par id croissant sur PostgreSQL.
    with Session(engine) as ss:
        lot_ids = []
        for k in (1, 2, 3):
            mk = EdrMachine(
                source_id=edr_source_id,
                id_edr=f"ZZ-TEST-EDR-LOT-{k}",
                nom_hote=f"ZZ-TEST-LOT-{k}",
                derniere_vue_le=disparue_ancienne,
                disparue_le=disparue_ancienne,
            )
            ss.add(mk)
            ss.flush()
            lot_ids.append(mk.id)
        ss.commit()
    lot_ids.sort()

    plafond_origine = edr_socle.PURGE_LOT_MAX
    edr_socle.PURGE_LOT_MAX = 2
    try:
        with Session(engine) as ss:
            n1 = edr_socle.purger_disparues(ss, maintenant_edr)
            restantes_apres_1 = [
                m.id for m in ss.exec(
                    select(EdrMachine).where(EdrMachine.id.in_(lot_ids)).order_by(EdrMachine.id)
                ).all()
            ]
            n2 = edr_socle.purger_disparues(ss, maintenant_edr)
            n3 = edr_socle.purger_disparues(ss, maintenant_edr)
    finally:
        edr_socle.PURGE_LOT_MAX = plafond_origine

    show("purge EDR plafond par passage : 2 puis 1 puis 0 par id croissant",
         n1 == 2 and restantes_apres_1 == [lot_ids[2]] and n2 == 1 and n3 == 0,
         (n1, restantes_apres_1, lot_ids, n2, n3))

    # Point 5 : croisement sur PostgreSQL reel entre ecriture passant par ordre_verrous.verrouiller_edr_machines
    # (modifiant edr_machines + tables filles edr_machine_cves / edr_machine_logiciels) et edr_socle.purger_disparues.
    from sqlalchemy import delete as sa_delete  # noqa: E402
    from app.ordre_verrous import verrouiller_edr_machines  # noqa: E402

    with Session(engine) as ss:
        m_c1 = EdrMachine(
            source_id=edr_source_id,
            id_edr="ZZ-TEST-EDR-X1",
            nom_hote="ZZ-TEST-X1",
            derniere_vue_le=disparue_ancienne,
            disparue_le=disparue_ancienne,
        )
        m_c2 = EdrMachine(
            source_id=edr_source_id,
            id_edr="ZZ-TEST-EDR-X2",
            nom_hote="ZZ-TEST-X2",
            derniere_vue_le=disparue_ancienne,
            disparue_le=disparue_ancienne,
        )
        m_c3 = EdrMachine(
            source_id=edr_source_id,
            id_edr="ZZ-TEST-EDR-X3",
            nom_hote="ZZ-TEST-X3",
            derniere_vue_le=disparue_ancienne,
            disparue_le=disparue_ancienne,
        )
        ss.add_all([m_c1, m_c2, m_c3])
        ss.flush()
        xc1_id, xc2_id, xc3_id = m_c1.id, m_c2.id, m_c3.id
        for mid, cve_s in ((xc1_id, "CVE-2026-99101"), (xc2_id, "CVE-2026-99102"), (xc3_id, "CVE-2026-99103")):
            ss.add(EdrMachineCve(machine_id=mid, cve_id=cve_s))
            ss.add(EdrMachineLogiciel(machine_id=mid, editeur="ZZ-TEST", produit="ZZ-TEST-CROISE", version="1.0"))
        ss.commit()

    ev_verrou_pris = threading.Event()
    ev_purge_faite = threading.Event()
    err_croisement = {"ecrivain": None, "purge": None, "count": None}

    def _ecrivain_edr():
        try:
            with Session(engine) as s_w:
                # Passe par la fonction commune (ordre id croissant, meme si la liste est inversee).
                tenus = verrouiller_edr_machines(s_w, EdrMachine.id.in_([xc2_id, xc1_id]))
                assert tenus == sorted([xc1_id, xc2_id]), f"ordre inattendu: {tenus}"
                ev_verrou_pris.set()
                ev_purge_faite.wait(timeout=5.0)
                for mid in tenus:
                    m_obj = s_w.get(EdrMachine, mid)
                    m_obj.disparue_le = None
                    s_w.add(m_obj)
                s_w.exec(sa_delete(EdrMachineCve).where(EdrMachineCve.machine_id.in_(tenus)))
                s_w.exec(sa_delete(EdrMachineLogiciel).where(EdrMachineLogiciel.machine_id.in_(tenus)))
                for mid in tenus:
                    s_w.add(EdrMachineCve(machine_id=mid, cve_id=f"CVE-2026-9920{mid % 10}"))
                    s_w.add(EdrMachineLogiciel(machine_id=mid, editeur="ZZ-TEST", produit="ZZ-TEST-CROISE-MAJ", version="2.0"))
                s_w.commit()
        except Exception as exc:  # noqa: BLE001
            err_croisement["ecrivain"] = repr(exc)
            ev_verrou_pris.set()

    def _purgeur_edr():
        try:
            ev_verrou_pris.wait(timeout=5.0)
            with Session(engine) as s_p:
                err_croisement["count"] = edr_socle.purger_disparues(s_p, maintenant_edr)
        except Exception as exc:  # noqa: BLE001
            err_croisement["purge"] = repr(exc)
        finally:
            ev_purge_faite.set()

    tw = threading.Thread(target=_ecrivain_edr, daemon=True)
    tp = threading.Thread(target=_purgeur_edr, daemon=True)
    tw.start()
    tp.start()
    tw.join(timeout=10.0)
    tp.join(timeout=10.0)

    with Session(engine) as ss:
        x1_ok = ss.get(EdrMachine, xc1_id)
        x2_ok = ss.get(EdrMachine, xc2_id)
        x3_ok = ss.get(EdrMachine, xc3_id)
        cves_x12 = ss.exec(select(EdrMachineCve).where(EdrMachineCve.machine_id.in_([xc1_id, xc2_id]))).all()
        logs_x12 = ss.exec(select(EdrMachineLogiciel).where(EdrMachineLogiciel.machine_id.in_([xc1_id, xc2_id]))).all()
        show("purge EDR croisee avec ecriture verrouiller_edr_machines : 0 erreur 40P01, 1 libre purgee, 2 tenues conservees",
             err_croisement["ecrivain"] is None and err_croisement["purge"] is None
             and err_croisement["count"] == 1
             and x1_ok is not None and x1_ok.disparue_le is None
             and x2_ok is not None and x2_ok.disparue_le is None
             and x3_ok is None
             and len(cves_x12) == 2 and len(logs_x12) == 2
             and all(lg.produit == "ZZ-TEST-CROISE-MAJ" for lg in logs_x12),
             (err_croisement, x1_ok is not None, x2_ok is not None, x3_ok is None, len(cves_x12), len(logs_x12)))
finally:
    if edr_source_id is not None:
        with Session(engine) as ss:
            src_net = ss.get(EdrSource, edr_source_id)
            if src_net is not None:
                ss.delete(src_net)
                ss.commit()

j("PUT", "/rgpd/retention", REGLAGES_AVANT_PUT)
s, r = j("GET", "/rgpd/retention")
show("reglages de conservation remis comme avant le passage", s == 200 and r == REGLAGES_AVANT, r)
print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
