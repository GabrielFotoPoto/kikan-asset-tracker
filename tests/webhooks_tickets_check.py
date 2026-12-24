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

"""Evenements sortants des tickets (#747) sur PostgreSQL reel : la lecture d'exclusion echoue sur une vraie erreur SQL,
changer_statut reussit et le nouveau statut est relu en base par une autre session.

SQLite ne le montre pas : sous PostgreSQL, une requete en erreur avorte la transaction et, sans point de sauvegarde, le
COMMIT qui suit l'annule sans lever d'erreur.

Usage :
  docker exec -i kiktest-api python - < tests/webhooks_tickets_check.py

Donnees fictives marquees ZZWH (nettoyees en fin de passage). Code de sortie 1 si un test echoue.
"""
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, "/app")
os.environ["KIKAN_WEBHOOK_ACTIF"] = "true"  # ce processus seulement ; la configuration est posee ci-dessous

from sqlalchemy import delete, event  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import tickets as svc  # noqa: E402
from app import webhooks  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import Ticket, TicketComment, TicketNature  # noqa: E402

MARQUEUR = "ZZWH"
NATURE = "zzwh_panne"
echecs = 0
recus = []


def verifier(libelle, condition, detail=""):
    global echecs
    echecs += not condition
    print(("PASS " if condition else "FAIL ") + libelle + (f" | {str(detail)[:200]}" if detail else ""))


class Recepteur(BaseHTTPRequestHandler):
    def do_POST(self):
        recus.append(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(204)
        self.end_headers()

    def log_message(self, *args):
        pass


def nettoyer():
    with Session(engine) as session:
        ids = select(Ticket.id).where(Ticket.titre.startswith(MARQUEUR))
        session.exec(delete(TicketComment).where(TicketComment.ticket_id.in_(ids)))
        session.exec(delete(Ticket).where(Ticket.titre.startswith(MARQUEUR)))
        session.exec(delete(TicketNature).where(TicketNature.code == NATURE))
        session.commit()


def statut_en_base(ticket_id):
    with Session(engine) as autre:
        return autre.get(Ticket, ticket_id).statut


def changer(session, ticket_id, statut):
    """Rend l'erreur levee, ou None si l'operation a reussi."""
    try:
        svc.changer_statut(session, None, ticket_id, statut, actor_name=MARQUEUR)
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        return type(exc).__name__
    webhooks.obtenir_expediteur().vider()
    return None


def verifier_lecture_en_echec():
    with Session(engine) as session:
        session.add(TicketNature(code=NATURE, libelle=f"{MARQUEUR} panne"))
        session.commit()
        ticket = svc.creer_ticket(session, None, nature_code=NATURE, titre=f"{MARQUEUR} ticket", description="fictif")
        webhooks.obtenir_expediteur().vider()
        verifier("temoin : lecture saine, la creation est envoyee", len(recus) == 1, len(recus))
        casses = []

        def casser(connexion, curseur, requete, parametres, contexte, plusieurs):
            if requete.startswith("SELECT tickets.reference") and "ticket_natures" in requete:
                casses.append(requete)
                return "SELECT 1 FROM zz_table_absente", {}
            return requete, parametres

        event.listen(engine, "before_cursor_execute", casser, retval=True)
        try:
            erreur = changer(session, ticket.id, "en_cours")
        finally:
            event.remove(engine, "before_cursor_execute", casser)
        verifier("la lecture d'exclusion a bien echoue en base", len(casses) == 1, len(casses))
        verifier("changer_statut reussit", erreur is None, erreur)
        verifier("le nouveau statut est relu par une autre session", statut_en_base(ticket.id) == "en_cours",
                 statut_en_base(ticket.id))
        verifier("aucun evenement envoye sans verification", len(recus) == 1, len(recus))


def main():
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), Recepteur)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    webhooks.recharger(webhooks.ConfigWebhook(
        actif=True, refus="", hote="127.0.0.1", port=serveur.server_port, chemin="/zz", https=False,
        secret="zz-secret-fictif-pour-essai-0123456789", evenements=webhooks.TYPES_TICKETS, ca_bundle="",
        timeout_sec=5.0, queue_max=10, tentatives=1))
    nettoyer()
    try:
        verifier_lecture_en_echec()
    finally:
        nettoyer()
        webhooks.obtenir_expediteur().arreter()
        serveur.shutdown()
    print(f"\n{'ECHEC' if echecs else 'OK'} : {echecs} test(s) en echec")
    sys.exit(1 if echecs else 0)


main()
