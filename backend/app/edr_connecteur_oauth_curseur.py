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
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import urllib.parse

from . import edr_import, edr_moteur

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

PAGE_MACHINES = 200
PAGE_CVES = 1_000
PAGE_LOGICIELS = 1_000
MAX_PAGES_PAR_CHEMIN = 200


@dataclass
class CollecteEdrApi:
    machines: list[edr_import.MachineLue]
    cves_total: int
    cves_ignorees: int
    logiciels_total: int
    sans_date: int
    etat_cves: str       # "lue" | "non_lue"
    etat_logiciels: str  # "lue" | "non_lue"


def _texte_borne(valeur, limite: int) -> str:
    if not isinstance(valeur, str):
        return ""
    propre = " ".join(valeur.split()).strip()
    return propre[:limite]


def _parser_horodatage(valeur) -> datetime | None:
    if not isinstance(valeur, str) or not valeur.strip():
        return None
    brut = valeur.strip()
    iso = brut[:-1] + "+00:00" if brut.endswith(("Z", "z")) else brut
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        return None
    if dt.tzinfo is not None:
        try:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        except (OverflowError, ValueError):
            return None
    return dt


def _extraire_curseur(payload: dict) -> str | None:
    """Extrait un curseur opaque ; refuse toute URL ou lien pointant vers un hote."""
    from . import edr_sync

    for cle in ("next_cursor", "next"):
        if cle not in payload or payload[cle] is None:
            continue
        brut = payload[cle]
        if not isinstance(brut, str):
            raise edr_sync.StructureInattendueEdrError("Curseur de pagination invalide")
        val = brut.strip()
        if not val:
            return None
        bas = val.lower()
        if "://" in bas or bas.startswith("//") or "/" in val:
            raise edr_sync.CurseurInvalideEdrError("Curseur de pagination contenant une adresse refuse")
        if len(val) > 4096:
            raise edr_sync.CurseurInvalideEdrError("Curseur de pagination trop long")
        return val
    return None


def _extraire_liste(payload: dict, cles: tuple[str, ...], partie: str) -> list:
    from . import edr_sync

    if not isinstance(payload, dict):
        raise edr_sync.StructureInattendueEdrError(f"Structure inattendue pour la partie {partie}")
    for cle in cles:
        if cle in payload:
            val = payload[cle]
            if not isinstance(val, list):
                raise edr_sync.StructureInattendueEdrError(f"Liste invalide pour la partie {partie}")
            return val
    raise edr_sync.StructureInattendueEdrError(f"Donnees manquantes pour la partie {partie}")


class ConnecteurOAuthCurseur:
    """Connecteur API EDR generique par jeton OAuth2 client-credentials et curseurs."""

    liste_blanche: frozenset[tuple[str, str]] = LISTE_BLANCHE

    def _obtenir_jeton(self, client, client_id: str, client_secret: str) -> str:
        from . import edr_sync

        corps = urllib.parse.urlencode({
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
            "scope": "read",
        }).encode("utf-8")
        statut, donnees = client.requete(
            "POST",
            CHEMIN_TOKEN,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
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

    def _paginer(
        self,
        client,
        chemin: str,
        *,
        entetes: dict[str, str],
        page_size: int,
        cles_liste: tuple[str, ...],
        partie: str,
        max_elements: int,
    ) -> list[dict]:
        from . import edr_sync

        resultats: list[dict] = []
        curseurs_vus: set[str] = set()
        curseur: str | None = None

        for num_page in range(1, MAX_PAGES_PAR_CHEMIN + 1):
            corps_dict: dict = {"page_size": page_size}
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
            items = _extraire_liste(payload, cles_liste, partie)
            for item in items:
                if not isinstance(item, dict):
                    raise edr_sync.StructureInattendueEdrError(f"Element invalide pour la partie {partie}")
                resultats.append(item)
                if len(resultats) > max_elements:
                    raise edr_sync.PlafondAtteintEdrError(f"Plafond atteint pour la partie {partie}")

            suivant = _extraire_curseur(payload)
            if not suivant:
                return resultats
            if suivant in curseurs_vus or suivant == curseur:
                raise edr_sync.CurseurDejaVuEdrError(f"Curseur deja vu pour la partie {partie}")
            curseurs_vus.add(suivant)
            if num_page >= MAX_PAGES_PAR_CHEMIN:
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

        tests: list[tuple[str, tuple[str, ...], str]] = [
            (CHEMIN_ENDPOINTS, ("endpoints", "items", "data"), "machines"),
        ]
        if lire_cves:
            tests.append((CHEMIN_CVES, ("cves", "items", "data"), "CVE"))
        if lire_logiciels:
            tests.append((CHEMIN_LOGICIELS, ("software", "logiciels", "items", "data"), "logiciels"))

        for chemin, cles, partie in tests:
            statut, donnees = client.requete(
                "POST",
                chemin,
                headers=entetes,
                body=json.dumps({"page_size": 1}).encode("utf-8"),
                partie=partie,
            )
            if statut != 200:
                raise edr_sync.erreur_http_partie(statut, partie)
            payload = edr_sync.decoder_json_objet(donnees, partie)
            _extraire_liste(payload, cles, partie)

        return {
            "ok": True,
            "etat_cves": "lue" if lire_cves else "non_lue",
            "etat_logiciels": "lue" if lire_logiciels else "non_lue",
        }

    def collecter(
        self,
        client,
        *,
        client_id: str,
        client_secret: str,
        account_id: str,
        lire_cves: bool,
        lire_logiciels: bool,
    ) -> CollecteEdrApi:
        """Collecte machines, puis CVE et/ou logiciels selon les parties actives."""
        from . import edr_sync

        jeton = self._obtenir_jeton(client, client_id, client_secret)
        entetes = self._entetes_api(jeton, account_id)

        brut_machines = self._paginer(
            client,
            CHEMIN_ENDPOINTS,
            entetes=entetes,
            page_size=PAGE_MACHINES,
            cles_liste=("endpoints", "items", "data"),
            partie="machines",
            max_elements=edr_import.MAX_MACHINES,
        )

        # Minimisation stricte : ni IP, ni MAC, ni utilisateur, ni alerte.
        machines_par_id: dict[str, dict] = {}
        sans_date = 0
        for item in brut_machines:
            id_edr = _texte_borne(item.get("id") or item.get("id_edr") or item.get("endpoint_id"), edr_import.MAX_LONGUEUR_ID_EDR)
            nom_hote = _texte_borne(
                item.get("host_name") or item.get("hostname") or item.get("nom_hote") or item.get("name"),
                edr_import.MAX_LONGUEUR_NOM_HOTE,
            )
            if not id_edr or not nom_hote:
                raise edr_sync.StructureInattendueEdrError("Machine sans identifiant ou nom d'hote")
            os_info = item.get("os_info") if isinstance(item.get("os_info"), dict) else {}
            os_nom = _texte_borne(
                item.get("os_nom") or item.get("os_name") or os_info.get("os_platform") or os_info.get("os_release_name"),
                200,
            ) or None
            serie = _texte_borne(item.get("serial_number") or item.get("numero_serie"), 120) or None
            uuid_mat = _texte_borne(item.get("uuid_materiel") or item.get("machine_id") or item.get("bios_uuid"), 64) or None
            vue_le = _parser_horodatage(item.get("last_seen_at") or item.get("derniere_vue_le"))
            if vue_le is None:
                sans_date += 1
            cle = id_edr.casefold()
            machines_par_id[cle] = {
                "id_edr": id_edr,
                "nom_hote": nom_hote,
                "numero_serie": serie,
                "uuid_materiel": uuid_mat,
                "os_nom": os_nom,
                "derniere_vue_le": vue_le,
                "cves": [],
                "cves_vues": set(),
                "logiciels": [],
                "logiciels_vus": set(),
            }

        cves_total = 0
        cves_ignorees = 0
        if lire_cves:
            brut_cves = self._paginer(
                client,
                CHEMIN_CVES,
                entetes=entetes,
                page_size=PAGE_CVES,
                cles_liste=("cves", "items", "data"),
                partie="CVE",
                max_elements=edr_import.MAX_CVES_TOTAL,
            )
            for item in brut_cves:
                ep_id = _texte_borne(item.get("endpoint_id") or item.get("machine_id") or item.get("id_edr"), edr_import.MAX_LONGUEUR_ID_EDR)
                brut_cve = item.get("cve_id") or item.get("cve")
                if not ep_id or not isinstance(brut_cve, str):
                    cves_ignorees += 1
                    continue
                norm = edr_moteur.normaliser_cve(brut_cve)
                if norm is None:
                    cves_ignorees += 1
                    continue
                cible = machines_par_id.get(ep_id.casefold())
                if cible is None:
                    continue
                if norm not in cible["cves_vues"]:
                    if len(cible["cves"]) >= edr_import.MAX_CVES_PAR_MACHINE:
                        raise edr_sync.PlafondAtteintEdrError("Plafond de CVE par machine atteint")
                    cible["cves_vues"].add(norm)
                    cible["cves"].append(norm)
                    cves_total += 1

        logiciels_total = 0
        if lire_logiciels:
            brut_log = self._paginer(
                client,
                CHEMIN_LOGICIELS,
                entetes=entetes,
                page_size=PAGE_LOGICIELS,
                cles_liste=("software", "logiciels", "items", "data"),
                partie="logiciels",
                max_elements=edr_import.MAX_LOGICIELS_TOTAL,
            )
            for item in brut_log:
                ep_id = _texte_borne(item.get("endpoint_id") or item.get("machine_id") or item.get("id_edr"), edr_import.MAX_LONGUEUR_ID_EDR)
                produit = _texte_borne(item.get("name") or item.get("produit"), 200)
                if not ep_id or not produit:
                    continue
                version = _texte_borne(item.get("version"), 100) or None
                editeur = _texte_borne(item.get("vendor") or item.get("publisher") or item.get("editeur"), 160) or None
                cible = machines_par_id.get(ep_id.casefold())
                if cible is None:
                    continue
                cle_l = (produit.casefold(), (version or "").casefold(), (editeur or "").casefold())
                if cle_l not in cible["logiciels_vus"]:
                    if len(cible["logiciels"]) >= edr_import.MAX_LOGICIELS_PAR_MACHINE:
                        raise edr_sync.PlafondAtteintEdrError("Plafond de logiciels par machine atteint")
                    cible["logiciels_vus"].add(cle_l)
                    cible["logiciels"].append(edr_import.LogicielLu(produit=produit, version=version, editeur=editeur))
                    logiciels_total += 1

        machines = [
            edr_import.MachineLue(
                id_edr=m["id_edr"],
                nom_hote=m["nom_hote"],
                numero_serie=m["numero_serie"],
                uuid_materiel=m["uuid_materiel"],
                os_nom=m["os_nom"],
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
        )
