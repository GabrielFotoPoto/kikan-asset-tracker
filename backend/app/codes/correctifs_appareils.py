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
"""Codes d'erreur des appareils d'un ticket de correctif (etape 4)."""
import re

CODES: dict[str, str] = {
    "Ligne d'appareil introuvable": "ticket_appareil_introuvable",
    "Liste d'identifiants trop longue": "ticket_appareil_liste_trop_longue",
    "Aucun appareil à ajouter": "ticket_appareil_rien_a_ajouter",
    "La liste des appareils vient de changer : rechargez le ticket": "ticket_appareil_liste_changee",
    "État d'appareil invalide": "ticket_appareil_etat_invalide",
    "Ce résultat ne se change pas ici : remettez d'abord l'appareil « à faire »": "ticket_appareil_resultat_bloque",
    "Indiquez l'outil de déploiement": "ticket_deploiement_outil_requis",
    "La date du déploiement ne peut pas être dans le futur": "ticket_deploiement_date_future",
    "La date du déploiement ne peut pas précéder l'ouverture du ticket": "ticket_deploiement_date_avant_ouverture",
    "Aucun appareil à traiter": "ticket_deploiement_sans_appareil",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Matériel inconnu : .+\. Rien n'a été ajouté$"), "ticket_appareil_materiel_inconnu"),
    (re.compile(r"^Identifiants inconnus : .+\. Rien n'a été ajouté$"), "ticket_appareil_identifiants_inconnus"),
    (re.compile(r"^Identifiants inconnus sur ce ticket : .+\. Rien n'a été modifié$"),
     "ticket_deploiement_identifiants_inconnus"),
    (re.compile(r"^Trop d'appareils en une fois \(max \d+\)$"), "ticket_appareil_trop_en_une_fois"),
    (re.compile(r"^Trop d'appareils sur ce ticket \(max \d+\)$"), "ticket_appareil_trop_sur_le_ticket"),
    (re.compile(r"^Lignes en échec inconnues ou hors traitement : .+\. Rien n'a été modifié$"),
     "ticket_deploiement_echecs_inconnus"),
    (re.compile(r"^\d+ appareils seraient notés corrigés, pas \d+ : rechargez la liste puis confirmez$"),
     "ticket_deploiement_nombre_change"),
)
