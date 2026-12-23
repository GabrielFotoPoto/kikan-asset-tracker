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

"""Export SIEM apres une rupture du journal, sur PostgreSQL : vrai collecteur TCP, vrais fils d'export, vraie commande de reprise.

Travaille dans une base jetable a part (zz_siem_reprise), jamais dans la base de la pile : arret durable, reprise, annonce unique,
collecteur injoignable, deux exportateurs, trou, transaction lente, purge, premiere activation, copie restauree, mise a jour.
Usage : bash tests/run_all.sh siem_reprise_check
"""
from datetime import timedelta
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

URL = make_url(os.environ["DATABASE_URL"])
BASE, COPIE = "zz_siem_reprise", "zz_siem_reprise_copie"
os.environ["DATABASE_URL"] = URL.set(database=BASE).render_as_string(hide_password=False)
os.environ["KIKAN_CONNECTEURS_RESEAU_PRIVE"] = "autoriser"
os.environ["KIKAN_SIEM_ACTIF"] = "false"
fails = 0


def show(nom, ok, detail=""):
    global fails
    fails += not ok
    print(("PASS " if ok else "FAIL ") + nom + (" | " + str(detail)[-400:] if detail != "" and not ok else ""), flush=True)


def administrer(*ordres):
    moteur = create_engine(URL, isolation_level="AUTOCOMMIT")
    with moteur.connect() as c:
        for ordre in ordres:
            c.execute(text(ordre))
    moteur.dispose()


class Collecteur:
    """Recepteur TCP (RFC 6587) : un message par connexion."""

    def __init__(self):
        self.messages, self.port = [], 0
        self.ouvrir()

    def ouvrir(self):
        self.serveur = socket.create_server(("127.0.0.1", self.port))
        self.port = self.serveur.getsockname()[1]
        threading.Thread(target=self._servir, args=(self.serveur,), daemon=True).start()

    def _servir(self, serveur):
        while True:
            try:
                connexion, _ = serveur.accept()
            except OSError:
                return
            with connexion:
                recu = b"".join(iter(lambda: connexion.recv(4096), b""))
            if recu:
                self.messages.append(recu.decode().split(" ", 1)[1])

    def fermer(self):
        self.serveur.shutdown(socket.SHUT_RDWR)
        self.serveur.close()

    def rangs(self):
        return [int(m[1]) for t in self.messages if (m := re.search(r' seq="(\d+)"', t))]

    def annonces(self):
        return [dict(re.findall(r'(\w+)="(\w+)"', t)) for t in self.messages if " trou-export " in t]


def attendre(condition, delai=15):
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        if condition():
            return True
        time.sleep(0.05)
    return False


try:
    administrer(*(f"DROP DATABASE IF EXISTS {base} WITH (FORCE)" for base in (BASE, COPIE)), f"CREATE DATABASE {BASE}")
    from alembic import command
    from sqlmodel import Session
    from app import appsettings, audit_chaine, purge, siem
    from app.db import _alembic_config, engine
    from app.models import Account, Role, utcnow

    siem.BACKOFF_MIN_SEC = siem.BACKOFF_MAX_SEC = 0.3
    command.upgrade(_alembic_config(), "head")
    collecteur = Collecteur()
    config = siem.ConfigSiem(actif=True, hote="127.0.0.1", port=collecteur.port, protocole="tcp", timeout_sec=2.0, signal_vie_sec=0)
    exportateurs = []

    def sql(ordre):
        with engine.begin() as c:
            res = c.execute(text(ordre))
            return res.all() if res.returns_rows else []

    def ecrire(nombre, jours=0):
        with Session(engine) as s:
            for _ in range(nombre):
                audit_chaine.ecrire_entree(s, "zz-test", "zz_action", ts=utcnow() - timedelta(days=jours))
            s.commit()

    def etat():
        with Session(engine) as s:
            rapport = audit_chaine.verifier_chaine(s)
        return rapport["statut"], rapport["motif_rupture"]

    def curseur():
        return int(sql(f"SELECT value FROM settings WHERE key = '{siem.CLE_CURSEUR}'")[0][0])

    def tete():
        return sql("SELECT max(chaine_seq) FROM audit_log")[0][0]

    def demarrer():
        exp = siem.ExpediteurSiem(config)
        exp.demarrer()
        exportateurs.append(exp)
        return exp

    def redemarrer():
        arreter()
        return demarrer()

    def arreter():
        while exportateurs:
            exportateurs.pop().arreter(delai_sec=5)

    def a_jour():
        return attendre(lambda: curseur() == tete())

    def bloque(exp):
        return attendre(lambda: exp.etat()["categorie_erreur"] == "chaine_rompue")

    def purger(jours=0):
        os.environ["KIKAN_SIEM_ACTIF"] = "true"
        try:
            with Session(engine) as s:
                return purge.purger_audit(s, "zz-test", now_utc=utcnow() + timedelta(days=jours))["supprimees"]
        except purge.RefusPurgeAudit as exc:
            return exc.motif
        finally:
            os.environ["KIKAN_SIEM_ACTIF"] = "false"

    def reprendre():
        res = subprocess.run([sys.executable, "-m", "app.audit_reprise", "--compte", "zz-info", "--motif", "Essai fictif de reprise", "--oui"],
                             cwd="/app", capture_output=True, text=True, timeout=120)
        if res.returncode:
            show("commande de reprise", False, res.stderr)
        return sql("SELECT max(chaine_seq) FROM audit_log WHERE action = 'audit_chaine_reprise'")[0][0]

    with Session(engine) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        s.add(Account(username="zz-info", password_hash="x", role=Role.informatique, actif=True))
        s.commit()
    ecrire(30, jours=300)
    ecrire(10, jours=5)

    # Premiere activation, puis purge legitime, puis activation sur un journal deja purge
    demarrer()
    ecrire(5)
    show("premiere activation : seules les nouvelles entrees partent", a_jour() and collecteur.rangs() == list(range(42, 47)), collecteur.rangs())
    supprimees = purger(jours=400)
    show("purge legitime : l'export continue sans annonce", supprimees == 46 and a_jour() and collecteur.annonces() == []
         and etat() == ("ok", None), (supprimees, etat()))
    arreter()
    sql("DELETE FROM settings WHERE key LIKE 'siem_%'")
    demarrer()
    a_jour()
    ecrire(2)
    show("nouvelle activation : ni arret ni annonce", a_jour() and collecteur.annonces() == [] and etat() == ("ok", None), collecteur.annonces())

    # Transaction lente : aucune annonce
    lente = Session(engine)
    audit_chaine.ecrire_entree(lente, "zz-test", "zz_lente")
    ecriture = threading.Thread(target=ecrire, args=(3,))
    ecriture.start()
    time.sleep(3)
    lente.commit()
    lente.close()
    ecriture.join()
    show("transaction lente : aucune annonce, aucun rang manquant", a_jour() and collecteur.annonces() == []
         and collecteur.rangs()[-4:] == list(range(tete() - 3, tete() + 1)), collecteur.rangs()[-6:])

    # Copie restauree : meme position, aucune alerte
    arreter()
    engine.dispose()
    administrer(f"CREATE DATABASE {COPIE} TEMPLATE {BASE}")
    copie = create_engine(URL.set(database=COPIE))
    moteur_reel, siem._moteur_db = siem._moteur_db, lambda: copie
    exp = siem.ExpediteurSiem(config)
    exp.demarrer()
    with Session(copie) as s:
        audit_chaine.ecrire_entree(s, "zz-test", "zz_copie")
        s.commit()
    attendu = tete() + 1
    recue = attendre(lambda: collecteur.rangs()[-1] == attendu)
    exp.arreter(delai_sec=5)
    with Session(copie) as s:
        show("copie restauree : export repris sans alerte", recue and collecteur.annonces() == []
             and audit_chaine.verifier_chaine(s)["statut"] == "ok", collecteur.messages[-2:])
    siem._moteur_db = moteur_reel
    copie.dispose()

    # Journal efface : arret durable
    exp = demarrer()
    a_jour()
    envoyes, dernier = len(collecteur.messages), curseur()
    arreter()
    sql("DELETE FROM audit_log")
    ecrire(3)
    exp = demarrer()
    show("journal efface : export arrete", bloque(exp) and etat()[0] == "rupture", exp.etat())
    ecrire(dernier + 20)
    exp = redemarrer()
    show("apres redemarrage et nouvelles ecritures : toujours arrete", bloque(exp) and tete() > dernier and curseur() == dernier
         and len(collecteur.messages) == envoyes and etat()[0] == "rupture", (curseur(), dernier))
    show("purge suspendue sans reprise", purger(jours=400) == 0)

    # Reprise, collecteur injoignable, deux exportateurs, annonce unique
    collecteur.fermer()
    reprise = reprendre()
    time.sleep(1.5)
    show("collecteur injoignable : curseur inchange et purge refusee", curseur() == dernier and purger(jours=400) == "garde_syslog", curseur())
    second = siem.ExpediteurSiem(config)
    second.demarrer()
    exportateurs.append(second)
    collecteur.ouvrir()
    a_jour()
    nouvelles = collecteur.annonces()
    show("reprise : une seule annonce, puis les entrees a partir de la reprise", len(nouvelles) == 1 and nouvelles[0]["cause"] == "reprise"
         and (nouvelles[0]["du"], nouvelles[0]["rang_suivant"]) == (str(dernier + 1), str(reprise))
         and int(nouvelles[0]["lignes_non_envoyees"]) >= dernier + 23 and collecteur.rangs()[-1] == tete()
         and min(collecteur.rangs()[collecteur.rangs().index(reprise):]) == reprise, nouvelles)
    show("purge relancee, rupture toujours reconnue", purger(jours=400) >= dernier + 23 and etat() == ("rupture", "rupture_reconnue"), etat())

    # Trou persistant
    a_jour()
    arreter()
    ecrire(3)
    manquant = tete() - 2
    sql(f"DELETE FROM audit_log WHERE chaine_seq = {manquant}")
    siem.TROU_DELAI_SEC = 3
    demarrer()
    time.sleep(1.5)
    show("trou recent : attente", curseur() == manquant - 1 and len(collecteur.annonces()) == 1)
    show("trou persistant : annonce, export poursuivi", a_jour() and [(a["cause"], a["du"], a["au"]) for a in collecteur.annonces()[1:]]
         == [("trou", str(manquant), str(manquant))], collecteur.annonces())

    # Etat laisse par une ancienne version : position signee absente et journal deja rompu
    arreter()
    sql(f"DELETE FROM settings WHERE key = '{siem.CLE_POINT}'")
    envoyes = len(collecteur.messages)
    ecrire(2)
    exp = demarrer()
    show("mise a jour sur un journal rompu : export arrete", bloque(exp) and len(collecteur.messages) == envoyes)
    reprise = reprendre()
    show("puis reprise : annonce aux rangs inconnus", a_jour() and collecteur.annonces()[-1]["du"] == "inconnu"
         and collecteur.annonces()[-1]["rang_suivant"] == str(reprise) and len(collecteur.annonces()) == 3, collecteur.annonces())
    arreter()

    lus = [json.dumps(m) for m in collecteur.messages if "trou-export" in m]
    show("annonces sans compte ni action", not any("zz" in m or "actor" in m for m in lus), lus)
    engine.dispose()
finally:
    administrer(*(f"DROP DATABASE IF EXISTS {base} WITH (FORCE)" for base in (BASE, COPIE)))

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
