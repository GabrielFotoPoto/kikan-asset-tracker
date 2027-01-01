# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini).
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
"""Adaptateur API EDR en lecture seule (OAuth2 client-credentials + pagination par curseur).

Ce module est le seul a connaitre les 4 chemins de protocole en lecture seule et l'en-tete de
compte : tout le moteur reseau, les garde-fous SSRF, les verrous et l'ecriture atomique sont
portes par edr_sync.py et edr_import.py.
"""
import base64
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import math
import re
import urllib.parse

from . import edr_import, edr_moteur
from .models import utcnow

CHEMIN_TOKEN = "/oauth2/token"
CHEMIN_ENDPOINTS = "/nebula/v1/endpoints"
CHEMIN_LOGICIELS = "/nebula/v1/assets/software"
CHEMIN_CVES = "/nebula/v1/cve"
ENTETE_COMPTE = "accountid"

LISTE_BLANCHE: frozenset[tuple[str, str]] = frozenset({
    ("POST", CHEMIN_TOKEN),
    ("POST", CHEMIN_ENDPOINTS),
    ("POST", CHEMIN_LOGICIELS),
    ("POST", CHEMIN_CVES),
})

MOTIF_ID_ENDPOINT = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
MOTIF_CHEMIN_ASSETS_ENDPOINT = re.compile(
    r"^/nebula/v1/endpoints/[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}/assets$"
)
MOTIFS_LISTE_BLANCHE: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("GET", MOTIF_CHEMIN_ASSETS_ENDPOINT),
)
MAX_LONGUEUR_MARQUE_MODELE = 100

PAGE_MACHINES = 200
PAGE_CVES = 1_000
PAGE_LOGICIELS = 500
MAX_PAGES_PAR_CHEMIN = 400


@dataclass
class CollecteEdrApi:
    machines: list[edr_import.MachineLue]
    cves_total: int
    cves_ignorees: int
    logiciels_total: int
    sans_date: int
    etat_cves: str       # "lue" | "non_lue"
    etat_logiciels: str  # "lue" | "non_lue"
    cves_machine_inconnue: int = 0
    logiciels_machine_inconnue: int = 0
    ou_avec_unite: int = 0
    ou_reconnues: int = 0
    ou_sans_unite: int = 0


def _texte_strict(valeur, *, nom_champ: str, limite: int, verifier_controle: bool = False) -> str:
    """Valide une chaine API selon les regles du CSV : pas de troncature silencieuse, controle/NUL refuses."""
    from . import edr_sync

    if valeur is None:
        return ""
    if not isinstance(valeur, str):
        raise edr_sync.StructureInattendueEdrError(f"Champ {nom_champ} invalide dans la réponse API EDR.")
    if verifier_controle and edr_import._CARACTERE_CONTROLE.search(valeur):
        raise edr_sync.StructureInattendueEdrError(
            f"Caractère de contrôle interdit dans {nom_champ} de la réponse API EDR."
        )
    propre = " ".join(valeur.split()).strip()
    if len(propre) > limite:
        raise edr_sync.StructureInattendueEdrError(f"Champ {nom_champ} trop long dans la réponse API EDR.")
    return propre


def _premier_texte_strict(
    *valeurs, nom_champ: str, limite: int, verifier_controle: bool = False
) -> str:
    """Retourne la premiere valeur non vide apres nettoyage strict (evite qu'une chaine vide bloque le repli)."""
    for valeur in valeurs:
        propre = _texte_strict(
            valeur,
            nom_champ=nom_champ,
            limite=limite,
            verifier_controle=verifier_controle,
        )
        if propre:
            return propre
    return ""


def _texte_borne(valeur, limite: int) -> str:
    if not isinstance(valeur, str):
        return ""
    propre = " ".join(valeur.split()).strip()
    return propre[:limite]


def _id_machine_strict(valeur) -> str:
    """Identifiant machine sans troncature : trop long ou invalide -> chaine vide (machine inconnue)."""
    if not isinstance(valeur, str):
        return ""
    propre = valeur.strip()
    if not propre or len(propre) > edr_import.MAX_LONGUEUR_ID_EDR:
        return ""
    if any(ord(c) < 32 or ord(c) == 127 for c in propre):
        return ""
    return propre


def _parser_horodatage(valeur, limite_futur: datetime) -> datetime | None:
    """Parse une date ISO ; une valeur presente mais illisible ou future est une erreur (comme le CSV)."""
    from . import edr_sync

    if valeur is None:
        return None
    if not isinstance(valeur, str):
        raise edr_sync.StructureInattendueEdrError("Date derniere_vue_le illisible dans la réponse API EDR.")
    brut = valeur.strip()
    if not brut:
        return None
    iso = brut[:-1] + "+00:00" if brut.endswith(("Z", "z")) else brut
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError as exc:
        raise edr_sync.StructureInattendueEdrError("Date derniere_vue_le illisible dans la réponse API EDR.") from exc
    if dt.tzinfo is not None:
        try:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        except (OverflowError, ValueError) as exc:
            raise edr_sync.StructureInattendueEdrError(
                "Date derniere_vue_le illisible dans la réponse API EDR."
            ) from exc
    if dt == datetime(1, 1, 1):
        return None
    if dt > limite_futur:
        raise edr_sync.StructureInattendueEdrError("Date derniere_vue_le dans le futur dans la réponse API EDR.")
    return dt


def _fusionner_champ_api(actuel, nouveau):
    from . import edr_sync

    if nouveau is None:
        return actuel
    if actuel is None:
        return nouveau
    if actuel != nouveau:
        raise edr_sync.StructureInattendueEdrError(
            "Champs machine incohérents pour un même identifiant dans la réponse API EDR."
        )
    return actuel


def _extraire_curseur(payload: dict) -> str | None:
    """Extrait le curseur opaque next_cursor ; refuse toute URL ou lien pointant vers un hote."""
    from . import edr_sync

    if "next_cursor" not in payload or payload["next_cursor"] is None:
        return None
    brut = payload["next_cursor"]
    if not isinstance(brut, str):
        raise edr_sync.StructureInattendueEdrError("Curseur de pagination invalide")
    val = brut.strip()
    if not val:
        return None
    bas = val.lower()
    if "://" in bas or bas.startswith("//"):
        raise edr_sync.CurseurInvalideEdrError("Curseur de pagination contenant une adresse refuse")
    if len(val) > 4096:
        raise edr_sync.CurseurInvalideEdrError("Curseur de pagination trop long")
    return val


def _extraire_liste(payload: dict, cle: str, partie: str) -> list:
    from . import edr_sync

    if not isinstance(payload, dict):
        raise edr_sync.StructureInattendueEdrError(f"Structure inattendue pour la partie {partie}")
    if cle not in payload:
        raise edr_sync.StructureInattendueEdrError(f"Donnees manquantes pour la partie {partie}")
    val = payload[cle]
    if not isinstance(val, list):
        raise edr_sync.StructureInattendueEdrError(f"Liste invalide pour la partie {partie}")
    return val


def _extraire_total_count(payload: dict, partie: str) -> int | None:
    from . import edr_sync

    if "total_count" not in payload or payload["total_count"] is None:
        return None
    val = payload["total_count"]
    if isinstance(val, bool) or not isinstance(val, int) or val < 0:
        raise edr_sync.StructureInattendueEdrError(f"Compteur total_count invalide pour la partie {partie}")
    return val


@dataclass(frozen=True)
class MarqueModeleEdr:
    marque: str | None = None
    modele: str | None = None
    avertissement: str | None = None


def est_id_endpoint_valide(valeur: str | None) -> bool:
    """Verifie le format UUID strict de l'identifiant avant toute construction d'URL."""
    if not isinstance(valeur, str):
        return False
    return MOTIF_ID_ENDPOINT.fullmatch(valeur) is not None


def _nettoyer_marque_modele(valeur, limite: int = MAX_LONGUEUR_MARQUE_MODELE) -> str | None:
    """Nettoie (controle, invisibles et bidirectionnels) et borne marque/modele ; None si absent ou non texte."""
    if not isinstance(valeur, str):
        return None
    sans_invisibles = edr_moteur._nettoyer_invisibles(valeur)
    propre = " ".join(sans_invisibles.split()).strip()[:limite]
    return propre or None


class ConnecteurOAuthCurseur:
    """Connecteur API EDR generique par jeton OAuth2 client-credentials et curseurs."""

    liste_blanche: frozenset[tuple[str, str]] = LISTE_BLANCHE
    motifs_liste_blanche: tuple[tuple[str, re.Pattern[str]], ...] = MOTIFS_LISTE_BLANCHE

    def _obtenir_jeton(self, client, client_id: str, client_secret: str) -> str:
        from . import edr_sync

        auth_basic = base64.b64encode(f"{client_id}:{client_secret}".encode("utf-8")).decode("ascii")
        corps = urllib.parse.urlencode({
            "grant_type": "client_credentials",
            "scope": "read",
        }).encode("utf-8")
        statut, donnees = client.requete(
            "POST",
            CHEMIN_TOKEN,
            headers={
                "Authorization": f"Basic {auth_basic}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            body=corps,
            partie="authentification",
        )
        if statut != 200:
            raise edr_sync.erreur_http_partie(statut, "authentification")
        payload = edr_sync.decoder_json_objet(donnees, "authentification")
        jeton = payload.get("access_token")
        if not isinstance(jeton, str) or not jeton.strip():
            raise edr_sync.StructureInattendueEdrError("Jeton absent de la reponse d'authentification")
        return jeton.strip()

    def _entetes_api(self, jeton: str, account_id: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {jeton}",
            ENTETE_COMPTE: account_id,
            "Content-Type": "application/json",
        }

    def _iterer_elements(
        self,
        client,
        chemin: str,
        *,
        entetes: dict[str, str],
        page_size: int,
        cle_liste: str,
        partie: str,
        max_elements: int,
        filtres: dict | None = None,
        message_plafond: str | None = None,
        max_pages: int | None = None,
    ) -> Iterator[dict]:
        """Itere les elements page par page sans accumuler les reponses JSON brutes en memoire."""
        from . import edr_sync

        nb_elements = 0
        curseurs_vus: set[str] = set()
        curseur: str | None = None
        total_attendu: int | None = None
        limite_pages = MAX_PAGES_PAR_CHEMIN if max_pages is None else max_pages

        for num_page in range(1, limite_pages + 1):
            corps_dict: dict = {"page_size": page_size}
            if filtres:
                corps_dict.update(filtres)
            if curseur is not None:
                corps_dict["next_cursor"] = curseur
            statut, donnees = client.requete(
                "POST",
                chemin,
                headers=entetes,
                body=json.dumps(corps_dict).encode("utf-8"),
                partie=partie,
            )
            if statut != 200:
                raise edr_sync.erreur_http_partie(statut, partie)
            payload = edr_sync.decoder_json_objet(donnees, partie)
            del donnees
            items = _extraire_liste(payload, cle_liste, partie)
            total_page = _extraire_total_count(payload, partie)
            if total_page is not None:
                total_attendu = total_page
            suivant = _extraire_curseur(payload)
            del payload

            for item in items:
                if not isinstance(item, dict):
                    raise edr_sync.StructureInattendueEdrError(f"Element invalide pour la partie {partie}")
                nb_elements += 1
                if nb_elements > max_elements:
                    raise edr_sync.PlafondAtteintEdrError(
                        message_plafond or f"Plafond atteint pour la partie {partie}"
                    )
                yield item
            del items

            if not suivant:
                if total_attendu is not None and nb_elements < total_attendu:
                    raise edr_sync.StructureInattendueEdrError(
                        f"Lecture incomplète pour la partie {partie} ({nb_elements} reçus sur {total_attendu} annoncés)."
                    )
                return
            if suivant in curseurs_vus or suivant == curseur:
                raise edr_sync.CurseurDejaVuEdrError(f"Curseur deja vu pour la partie {partie}")
            curseurs_vus.add(suivant)
            if num_page >= limite_pages:
                raise edr_sync.PlafondAtteintEdrError(f"Plafond de pages atteint pour la partie {partie}")
            curseur = suivant

        raise edr_sync.PlafondAtteintEdrError(f"Plafond de pages atteint pour la partie {partie}")

    def tester_connexion(
        self,
        client,
        *,
        client_id: str,
        client_secret: str,
        account_id: str,
        lire_cves: bool,
        lire_logiciels: bool,
    ) -> dict:
        """Verifie l'authentification et l'acces en lecture seule aux parties activees (1 element)."""
        from . import edr_sync

        jeton = self._obtenir_jeton(client, client_id, client_secret)
        entetes = self._entetes_api(jeton, account_id)

        tests: list[tuple[str, str, str, dict]] = [
            (CHEMIN_ENDPOINTS, "endpoints", "machines", {"page_size": 1, "is_deleted": False}),
        ]
        if lire_cves:
            tests.append((CHEMIN_CVES, "results", "CVE", {"page_size": 1}))
        if lire_logiciels:
            tests.append((CHEMIN_LOGICIELS, "assets", "logiciels", {"page_size": 1}))

        for chemin, cle, partie, corps_dict in tests:
            statut, donnees = client.requete(
                "POST",
                chemin,
                headers=entetes,
                body=json.dumps(corps_dict).encode("utf-8"),
                partie=partie,
            )
            if statut != 200:
                raise edr_sync.erreur_http_partie(statut, partie)
            payload = edr_sync.decoder_json_objet(donnees, partie)
            _extraire_liste(payload, cle, partie)

        return {
            "ok": True,
            "etat_cves": "lue" if lire_cves else "non_lue",
            "etat_logiciels": "lue" if lire_logiciels else "non_lue",
        }

    def lire_marque_modele(
        self,
        client,
        *,
        client_id: str,
        client_secret: str,
        account_id: str,
        ids_endpoints: list[str],
    ) -> dict[str, MarqueModeleEdr]:
        """Lit computer_info.manufacturer et computer_info.model par GET /nebula/v1/endpoints/{id}/assets.

        Minimisation stricte : seul le couple (marque, modele) borne et nettoye est conserve ;
        le reste de la reponse est immediatement oublie, jamais journalise ni renvoye.
        Un identifiant hors format ne declenche aucun appel (C27).
        """
        from . import edr_sync

        resultats: dict[str, MarqueModeleEdr] = {}
        valides: list[str] = []
        for id_edr in ids_endpoints:
            if not est_id_endpoint_valide(id_edr):
                resultats[id_edr] = MarqueModeleEdr(
                    avertissement="Identifiant EDR hors format : marque et modèle non complétés."
                )
            elif id_edr not in resultats:
                valides.append(id_edr)

        if not valides:
            return resultats

        jeton = self._obtenir_jeton(client, client_id, client_secret)
        entetes = {
            "Authorization": f"Bearer {jeton}",
            ENTETE_COMPTE: account_id,
        }

        for id_edr in valides:
            if id_edr in resultats:
                continue
            chemin = f"/nebula/v1/endpoints/{id_edr}/assets"
            try:
                statut, donnees = client.requete(
                    "GET",
                    chemin,
                    headers=entetes,
                    partie="materiel",
                )
            except edr_sync.ReponseTropVolumineuseEdrError:
                resultats[id_edr] = MarqueModeleEdr(
                    avertissement="Réponse EDR trop volumineuse : marque et modèle non complétés."
                )
                continue
            except edr_sync.ReponseInvalideEdrError:
                resultats[id_edr] = MarqueModeleEdr(
                    avertissement="Réponse EDR invalide : marque et modèle non complétés."
                )
                continue

            if statut == 404:
                resultats[id_edr] = MarqueModeleEdr(
                    avertissement="Machine introuvable dans l'API EDR : marque et modèle non complétés."
                )
                continue
            if statut != 200:
                raise edr_sync.erreur_http_partie(statut, "materiel")

            try:
                payload = edr_sync.decoder_json_objet(donnees, "materiel")
            except edr_sync.StructureInattendueEdrError:
                resultats[id_edr] = MarqueModeleEdr(
                    avertissement="Réponse EDR mal formée : marque et modèle non complétés."
                )
                continue
            finally:
                del donnees

            ci = payload.get("computer_info")
            marque = _nettoyer_marque_modele(ci.get("manufacturer")) if isinstance(ci, dict) else None
            modele = _nettoyer_marque_modele(ci.get("model")) if isinstance(ci, dict) else None
            del payload
            avertissement = (
                "Marque et modèle absents dans la réponse API EDR."
                if marque is None and modele is None
                else None
            )
            resultats[id_edr] = MarqueModeleEdr(marque=marque, modele=modele, avertissement=avertissement)

        return resultats

    def collecter(
        self,
        client,
        *,
        client_id: str,
        client_secret: str,
        account_id: str,
        lire_cves: bool,
        lire_logiciels: bool,
        max_cves_par_machine: int = edr_import.MAX_CVES_PAR_MACHINE,
        max_cves_total: int = edr_import.MAX_CVES_TOTAL,
        max_logiciels_par_machine: int = edr_import.MAX_LOGICIELS_PAR_MACHINE,
        correspondance_ou: list[dict] | None = None,
        suivre_dernier_utilisateur: bool = False,
        comptes_ignores: list[str] | tuple[str, ...] | None = None,
        index_salaries: edr_moteur.IndexSalariesEdr | None = None,
    ) -> CollecteEdrApi:
        """Collecte machines, puis CVE et/ou logiciels selon les parties actives."""
        from . import edr_sync

        jeton = self._obtenir_jeton(client, client_id, client_secret)
        entetes = self._entetes_api(jeton, account_id)

        # Minimisation stricte : ni IP, ni MAC, ni utilisateur, ni alerte.
        # Projection au fil des pages : seuls les champs utiles sont conserves en memoire.
        limite_futur = utcnow() + timedelta(days=1)
        regles_ou = edr_moteur.preparer_regles_ou(correspondance_ou)
        machines_par_id: dict[str, dict] = {}
        for item in self._iterer_elements(
            client,
            CHEMIN_ENDPOINTS,
            entetes=entetes,
            page_size=PAGE_MACHINES,
            cle_liste="endpoints",
            partie="machines",
            max_elements=edr_import.MAX_MACHINES,
            filtres={"is_deleted": False},
        ):
            agent = item.get("agent") if isinstance(item.get("agent"), dict) else {}
            machine = item.get("machine") if isinstance(item.get("machine"), dict) else {}
            id_edr = _premier_texte_strict(
                agent.get("machine_id"),
                machine.get("id"),
                nom_champ="id_edr",
                limite=edr_import.MAX_LONGUEUR_ID_EDR,
                verifier_controle=True,
            )
            nom_hote = _premier_texte_strict(
                agent.get("fully_qualified_host_name"),
                agent.get("host_name"),
                nom_champ="nom_hote",
                limite=edr_import.MAX_LONGUEUR_NOM_HOTE,
                verifier_controle=True,
            )
            if not id_edr or not nom_hote:
                raise edr_sync.StructureInattendueEdrError("Machine sans identifiant ou nom d'hote")
            os_info = agent.get("os_info") if isinstance(agent.get("os_info"), dict) else {}
            os_nom = _texte_borne(
                os_info.get("os_release_name") or os_info.get("os_platform") or os_info.get("os_type"),
                200,
            ) or None
            os_type = _texte_borne(os_info.get("os_type"), 64) or None
            os_version = _texte_borne(
                os_info.get("os_version") or os_info.get("os_release_version"),
                120,
            ) or None
            serie_norm = edr_moteur.normaliser_numero_serie(
                agent.get("serial_number") if isinstance(agent.get("serial_number"), str) else None
            )
            serie = serie_norm[:120] if serie_norm else None
            ad = agent.get("active_directory") if isinstance(agent.get("active_directory"), dict) else {}
            ad_machine = ad.get("machine") if isinstance(ad.get("machine"), dict) else {}
            ou_propre = edr_moteur.nettoyer_ou_edr(ad_machine.get("ou"))
            a_ou = ou_propre is not None
            type_propose_id = (
                edr_moteur.resoudre_type_propose_ou_preparees(ou_propre, regles_ou)
                if a_ou and regles_ou
                else None
            )
            del ou_propre
            dernier_utilisateur_id: int | None = None
            if suivre_dernier_utilisateur:
                ad_user = ad.get("user") if isinstance(ad.get("user"), dict) else {}
                sam_brut = ad_user.get("sam_account_name")
                display_brut = ad_user.get("display_name")
                last_user_brut = agent.get("last_user")
                if not last_user_brut:
                    last_user_brut = machine.get("last_user")
                dernier_utilisateur_id = edr_moteur.resoudre_salarie_edr(
                    sam_account_name=sam_brut,
                    last_user=last_user_brut,
                    display_name=display_brut,
                    index=index_salaries,
                    comptes_ignores=comptes_ignores if comptes_ignores is not None else edr_moteur.COMPTES_IGNORES_DEFAUT,
                )
                del ad_user, sam_brut, display_brut, last_user_brut
            vue_le = _parser_horodatage(machine.get("last_day_seen"), limite_futur)
            if vue_le is None:
                vue_le = _parser_horodatage(agent.get("at"), limite_futur)
            cle = id_edr.casefold()
            existant = machines_par_id.get(cle)
            if existant is None:
                machines_par_id[cle] = {
                    "id_edr": id_edr,
                    "nom_hote": nom_hote,
                    "numero_serie": serie,
                    "uuid_materiel": None,
                    "os_nom": os_nom,
                    "os_type": os_type,
                    "os_version": os_version,
                    "type_propose_id": type_propose_id,
                    "a_ou": a_ou,
                    "dernier_utilisateur_id": dernier_utilisateur_id,
                    "derniere_vue_le": vue_le,
                    "cves": [],
                    "cves_vues": set(),
                    "logiciels": [],
                    "logiciels_vus": set(),
                }
            else:
                if existant["nom_hote"] != nom_hote:
                    raise edr_sync.StructureInattendueEdrError(
                        "Champs machine incohérents pour un même identifiant dans la réponse API EDR."
                    )
                existant["numero_serie"] = _fusionner_champ_api(existant["numero_serie"], serie)
                existant["os_nom"] = _fusionner_champ_api(existant["os_nom"], os_nom)
                existant["os_type"] = _fusionner_champ_api(existant["os_type"], os_type)
                existant["os_version"] = _fusionner_champ_api(existant["os_version"], os_version)
                if a_ou and not existant["a_ou"]:
                    existant["a_ou"] = True
                    existant["type_propose_id"] = type_propose_id
                if dernier_utilisateur_id is not None and existant["dernier_utilisateur_id"] is None:
                    existant["dernier_utilisateur_id"] = dernier_utilisateur_id
                # Une machine peut communiquer entre deux pages : on conserve la date la plus recente.
                if vue_le is not None and (
                    existant["derniere_vue_le"] is None or vue_le > existant["derniere_vue_le"]
                ):
                    existant["derniere_vue_le"] = vue_le

        sans_date = sum(1 for m in machines_par_id.values() if m["derniere_vue_le"] is None)
        ou_avec_unite = sum(1 for m in machines_par_id.values() if m["a_ou"])
        ou_reconnues = sum(1 for m in machines_par_id.values() if m["type_propose_id"] is not None)
        ou_sans_unite = len(machines_par_id) - ou_avec_unite

        cves_total = 0
        cves_ignorees = 0
        cves_machine_inconnue = 0
        if lire_cves:
            nb_cves_recues = 0
            max_pages_cves = max(MAX_PAGES_PAR_CHEMIN, 2 * math.ceil(max_cves_total / PAGE_CVES))
            for item in self._iterer_elements(
                client,
                CHEMIN_CVES,
                entetes=entetes,
                page_size=PAGE_CVES,
                cle_liste="results",
                partie="CVE",
                max_elements=max_cves_total,
                message_plafond=edr_import.message_plafond_total_cves(max_cves_total),
                max_pages=max_pages_cves,
            ):
                nb_cves_recues += 1
                ep_id = _id_machine_strict(item.get("machine_id"))
                brut_cve = item.get("cve_id")
                if not ep_id:
                    cves_machine_inconnue += 1
                    continue
                if not isinstance(brut_cve, str):
                    cves_ignorees += 1
                    continue
                norm = edr_moteur.normaliser_cve(brut_cve)
                if norm is None:
                    cves_ignorees += 1
                    continue
                cible = machines_par_id.get(ep_id.casefold())
                if cible is None:
                    cves_machine_inconnue += 1
                    continue
                if norm not in cible["cves_vues"]:
                    if len(cible["cves"]) >= max_cves_par_machine:
                        raise edr_sync.PlafondAtteintEdrError(
                            edr_import.message_plafond_par_machine("cves", max_cves_par_machine)
                        )
                    cible["cves_vues"].add(norm)
                    cible["cves"].append(norm)
                    cves_total += 1
            for m in machines_par_id.values():
                m["cves_vues"].clear()
            if nb_cves_recues and cves_total == 0:
                raise edr_sync.StructureInattendueEdrError(
                    "Aucune CVE valide ou rattachée à une machine connue dans la réponse API EDR."
                )

        logiciels_total = 0
        logiciels_machine_inconnue = 0
        if lire_logiciels:
            nb_log_recus = 0
            for item in self._iterer_elements(
                client,
                CHEMIN_LOGICIELS,
                entetes=entetes,
                page_size=PAGE_LOGICIELS,
                cle_liste="assets",
                partie="logiciels",
                max_elements=edr_import.MAX_LOGICIELS_TOTAL,
            ):
                nb_log_recus += 1
                ep_id = _id_machine_strict(item.get("machine_id"))
                produit = _texte_borne(item.get("normalized_product") or item.get("product"), 200)
                if not ep_id:
                    logiciels_machine_inconnue += 1
                    continue
                if not produit:
                    continue
                version = _texte_borne(
                    item.get("normalized_installed_version") or item.get("installed_version"),
                    100,
                ) or None
                editeur = _texte_borne(item.get("normalized_vendor") or item.get("vendor"), 160) or None
                cible = machines_par_id.get(ep_id.casefold())
                if cible is None:
                    logiciels_machine_inconnue += 1
                    continue
                cle_l = (produit.casefold(), (version or "").casefold(), (editeur or "").casefold())
                if cle_l not in cible["logiciels_vus"]:
                    if len(cible["logiciels"]) >= max_logiciels_par_machine:
                        raise edr_sync.PlafondAtteintEdrError(
                            edr_import.message_plafond_par_machine("logiciels", max_logiciels_par_machine)
                        )
                    cible["logiciels_vus"].add(cle_l)
                    cible["logiciels"].append(edr_import.LogicielLu(produit=produit, version=version, editeur=editeur))
                    logiciels_total += 1
            for m in machines_par_id.values():
                m["logiciels_vus"].clear()
            if nb_log_recus and logiciels_total == 0:
                raise edr_sync.StructureInattendueEdrError(
                    "Aucun logiciel valide ou rattaché à une machine connue dans la réponse API EDR."
                )

        machines = [
            edr_import.MachineLue(
                id_edr=m["id_edr"],
                nom_hote=m["nom_hote"],
                numero_serie=m["numero_serie"],
                uuid_materiel=m["uuid_materiel"],
                os_nom=m["os_nom"],
                os_type=m["os_type"],
                os_version=m["os_version"],
                type_propose_id=m["type_propose_id"],
                dernier_utilisateur_id=m["dernier_utilisateur_id"],
                derniere_vue_le=m["derniere_vue_le"],
                cves=tuple(m["cves"]),
                logiciels=tuple(m["logiciels"]),
            )
            for m in machines_par_id.values()
        ]
        return CollecteEdrApi(
            machines=machines,
            cves_total=cves_total,
            cves_ignorees=cves_ignorees,
            logiciels_total=logiciels_total,
            sans_date=sans_date,
            etat_cves="lue" if lire_cves else "non_lue",
            etat_logiciels="lue" if lire_logiciels else "non_lue",
            cves_machine_inconnue=cves_machine_inconnue,
            logiciels_machine_inconnue=logiciels_machine_inconnue,
            ou_avec_unite=ou_avec_unite,
            ou_reconnues=ou_reconnues,
            ou_sans_unite=ou_sans_unite,
        )
