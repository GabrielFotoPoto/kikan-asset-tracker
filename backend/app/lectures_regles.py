# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (ChatGPT, OpenAI).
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

"""Droits des nouvelles lectures /v1 et projection des statistiques du parc."""
DROITS_COMMUNS = frozenset({
    "fiche_materiel_lecture", "retours_stock_lecture", "stats_parc_lecture",
    "detentions_lecture", "recherche_lecture", "previsions_lecture",
})
DROITS_INFORMATIQUE = frozenset({
    "renouvellements_lecture", "pieces_jointes_tickets_lecture",
    "compteurs_tickets_lecture", "stats_tickets_lecture",
})
DROITS_LECTURES = DROITS_COMMUNS | DROITS_INFORMATIQUE
RECHERCHE_V1 = "/v1/recherche"
TICKET_SENSIBLE = ("signale", "incident")


# --- Lectures /v1 et leur trace (critere 8 : tests/api_couverture_check.py) ---
# Toute lecture /v1 (GET, et POST classe lecture) est dans une liste et une seule. TRACEES : trace au journal ou en file avant
# l'envoi, sinon 503 (audit.audit_lecture). A_TRACER : donnees personnelles pas encore tracees ainsi, avec leur lot ;
# vide depuis L4, et le controle refuse qu'elle se remplisse.
# Exceptions avec perte_admise=True (aucune donnee personnelle ni secret) : GET /v1/audit/integrite (sert quand le journal va
# mal ; limite : il compte la file d'attente, donc file illisible -> 503 sans rien compter) et les lectures d'etat/reglages
# connecteurs (/v1/import/lots, /v1/sso/etat, /v1/glpi/config, /v1/glpi/historique, /v1/ldap/etat, /v1/webhooks/etat) : ni
# journal ni file, la reponse est rendue dans le delai borne et l'entree comptee perdue.
LECTURES_TRACEES = frozenset({
    "GET /v1/users",
    "GET /v1/users/{id_externe}",
    "GET /v1/users/{id_externe}/arrivee",
    "GET /v1/users/{id_externe}/materiel-detenu",
    "GET /v1/users/{id_externe}/parcours-depart",
    "POST /v1/recherche",
    "GET /v1/besoins",
    "GET /v1/remises",
    "GET /v1/remises/{remise_id}",
    "GET /v1/preparations-signature",
    "GET /v1/preparations-signature/{preparation_id}",
    "GET /v1/referentiels/postes/demandes/{demande_id}",
    "GET /v1/parametres/postes/demandes",
    "GET /v1/vm",
    "GET /v1/vm/sources",
    "GET /v1/vm/reglages",
    "GET /v1/vm/{vm_id}",
    "GET /v1/tickets",
    "GET /v1/tickets/{reference}",
    "GET /v1/tickets/{reference}/pieces-jointes",
    "GET /v1/remises/{remise_id}/document",
    "GET /v1/users/{id_externe}/applications",
    "GET /v1/tickets/{reference}/pieces-jointes/{pj_id}",
    "GET /v1/chartes/{policy_id}/fichier",
    "GET /v1/chartes/{policy_id}/source",
    "GET /v1/tickets/{reference}/securite",
    "GET /v1/tickets/{reference}/correctif",
    "GET /v1/materiel/{asset_id}",
    "GET /v1/rapports/detentions",
    "GET /v1/audit",
    "GET /v1/audit/integrite",
    "GET /v1/revues/acces",
    "GET /v1/revues/anomalies",
    "GET /v1/revues/retraits",
    "POST /v1/revues/{revue_id}/lignes/recherche",
    "GET /v1/revues/{revue_id}/rapport",
    "GET /v1/rgpd/retention",
    "GET /v1/rgpd/etat",
    "GET /v1/rgpd/purge-audit/etat",
    "GET /v1/rgpd/purge-preview",
    "GET /v1/rgpd/documents",
    "GET /v1/parametres/etat",
    "GET /v1/stockage/etat",
    "GET /v1/sauvegardes/etat",
    "GET /v1/emails/config",
    "GET /v1/emails/apercu",
    "GET /v1/apropos",
    "GET /v1/apropos/mise-a-jour",
    "GET /v1/import/lots/{lot_id}/annulation",
    "GET /v1/comptes",
    "GET /v1/jetons",
    "GET /v1/entites",
    "GET /v1/entites/{entite_id}",
    "GET /v1/tickets/{reference}/correctif/appareils",
    "GET /v1/tickets/{reference}/correctif/propositions-edr",
    "GET /v1/edr/changements",
    "POST /v1/glpi/import/apercu",
    "POST /v1/glpi/export/apercu",
})
# Sans trace, par choix : reponse sans donnee sur une personne, ou l'une de ces trois raisons.
# Confirmations : seul l'assistant qui a propose, dans la meme conversation, relit le statut ; l'ecriture est deja au journal.
# Machines virtuelles (liste, sources), materiel, renouvellements : hors perimetre valide, meme si un nom de poste rappelle quelqu'un.
# Textes saisis par un administrateur : non traces.
LECTURES_SANS_TRACE = frozenset({
    "GET /v1/me",
    "GET /v1/referentiels/{type}",
    "GET /v1/referentiels/{type}/complet",
    "GET /v1/confirmations/{confirmation_id}",
    "GET /v1/assets",
    "GET /v1/applications",
    "GET /v1/applications/{application_id}",
    "GET /v1/tickets/natures",
    "GET /v1/tickets/compteurs",
    "GET /v1/materiel/catalogue/marques",
    "GET /v1/materiel/catalogue/modeles",
    "GET /v1/materiel/retours-stock",
    "GET /v1/parametres/tickets",
    "GET /v1/parametres/postes/reglages",
    "GET /v1/parametres/previsions",
    "GET /v1/parametres/renouvellements",
    "GET /v1/parametres/accueil",
    "GET /v1/parametres/marques",
    "GET /v1/parametres/modeles",
    "GET /v1/parametres/couts",
    "GET /v1/branding",
    "GET /v1/branding/icone",
    "GET /v1/parametres/pdf",
    "GET /v1/parametres/pdf/apercu",
    "GET /v1/parametres/pdf/logo",
    "GET /v1/chartes",
    "GET /v1/renouvellements",
    "GET /v1/stats",
    "GET /v1/stats/tickets",
    "GET /v1/previsions",
    "GET /v1/revues",
    "GET /v1/revues/periodique",
    "GET /v1/revues/{revue_id}",
    "GET /v1/parametres/revue-acces",
    "GET /v1/parametres/revue-acces/applications/{application_id}",
    "GET /v1/import/specs",
    "GET /v1/import/modeles/{kind}",
    "GET /v1/import/lots",
    "GET /v1/sso/etat",
    "GET /v1/glpi/config",
    "GET /v1/glpi/historique",
    "GET /v1/ldap/etat",
    "GET /v1/webhooks/etat",
    "GET /v1/correctifs/avis",
    "GET /v1/edr/reglages",
    "GET /v1/edr/sources",
    "GET /v1/edr/api/etat",
})
LECTURES_A_TRACER: dict[str, str] = {}


def statistiques_parc(resultat: dict, role: str, *, avec_service: bool) -> dict:
    """Conserve les agrégats, avec les restrictions de chaque profil."""
    sortie = {
        **resultat,
        "renouvellements_12m": {"count": resultat["renouvellements_12m"]["count"]},
        "renouvellements": {cle: resultat["renouvellements"][cle] for cle in ("du", "au", "count")},
    }
    if role == "rh":
        sortie["besoins_a_traiter"] = None
    if not avec_service:
        sortie.pop("par_service", None)
        sortie.pop("par_service_masque", None)
    return sortie
