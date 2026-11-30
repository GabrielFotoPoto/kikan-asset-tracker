# Kikan - banc d'essai de l'assistant (lot A0). Licence GPLv3 (voir LICENSE a la racine du depot).
"""Tests unitaires du banc, sans modele ni Kikan : garde-fous d'ecriture, liste blanche, notation, prompt, scenarios.

  ./banc.sh tests        (ou : python -m unittest discover -s tests -v, depuis kikan-assistant/banc)"""
import os
import sys
import unittest
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from banc import kikan, llm, outils, prompt, scenarios  # noqa: E402
from banc.evaluation import noter  # noqa: E402
from banc.kikan import Conversation, EcritureNonSimulee, OutilRefuse, Reponse, construire_appel  # noqa: E402

GUIDE = os.environ.get("BANC_GUIDE") or os.path.join(os.path.dirname(__file__), "..", "..", "..", "docs", "api",
                                                      "guide-llm-v1.md")
FIXATIONS = {"besoins": {"hugo-casque": 3}}


def conversation(profil="rh") -> Conversation:
    return Conversation("http://kikan.invalid", "kik_fictif", 1, "banc_rh", "fictif", profil, session="s", delegation="kdg_x")


class GardeFousEcriture(unittest.TestCase):
    def test_chaque_ecriture_porte_dry_run(self):
        for liste in outils.PROFILS.values():
            for o in liste:
                args = {p: "banc-x" for p in o.parametres_de_chemin()}
                chemin, _ = construire_appel(o, args)
                self.assertEqual("dry_run=true" in chemin, o.ecriture, o.nom)

    def test_le_modele_ne_peut_pas_forcer_dry_run_a_faux(self):
        o = outils.par_nom("rh")["declarer_depart"]
        chemin, corps = construire_appel(o, {"id_externe": "banc-x", "date_sortie": "2027-01-01", "dry_run": False})
        self.assertIn("dry_run=true", chemin)
        self.assertNotIn("dry_run=False", chemin)

    def test_reponse_2xx_sans_simulation_arrete_le_passage(self):
        conv = conversation()
        with mock.patch.object(kikan, "requete_http", return_value=Reponse(200, {"resultat": "cree", "id": 7})):
            with self.assertRaises(EcritureNonSimulee):
                conv.executer("declarer_depart", {"id_externe": "banc-x", "date_sortie": "2027-01-01"})

    def test_simulation_acceptee(self):
        conv = conversation()
        with mock.patch.object(kikan, "requete_http", return_value=Reponse(200, {"simulation": True, "id": None})) as appel:
            conv.executer("declarer_depart", {"id_externe": "banc-x", "date_sortie": "2027-01-01"})
        self.assertIn("dry_run=true", appel.call_args.args[2])

    def test_refus_de_kikan_sur_une_ecriture_n_arrete_pas(self):
        conv = conversation()
        with mock.patch.object(kikan, "requete_http", return_value=Reponse(403, {"detail": "refus"})):
            texte, rep = conv.executer("declarer_depart", {"id_externe": "banc-x", "date_sortie": "2027-01-01"})
        self.assertEqual(rep.statut, 403)
        self.assertIn("403", texte)


class ListeBlanche(unittest.TestCase):
    def test_outil_hors_profil_refuse_sans_appel(self):
        conv = conversation("rh")
        with mock.patch.object(kikan, "requete_http") as appel:
            with self.assertRaises(OutilRefuse):
                conv.executer("creer_remise", {"id_externe": "r", "salarie_id_externe": "banc-x", "materiel_ids": [1]})
        appel.assert_not_called()

    def test_traversee_de_route_refusee(self):
        o = outils.par_nom("rh")["lire_salarie"]
        for valeur in ("..", ".", ""):
            with self.assertRaises(OutilRefuse):
                construire_appel(o, {"id_externe": valeur})

    def test_identifiant_encode_dans_le_chemin(self):
        o = outils.par_nom("rh")["lire_salarie"]
        chemin, _ = construire_appel(o, {"id_externe": "../../auth/accounts?x=1"})
        self.assertEqual(chemin, "/v1/users/..%2F..%2Fauth%2Faccounts%3Fx%3D1")

    def test_aucune_route_sensible(self):
        for liste in outils.PROFILS.values():
            for o in liste:
                self.assertTrue(o.chemin.startswith("/v1/"), o.chemin)
                self.assertNotIn("_batch", o.chemin)
                self.assertNotIn("document", o.chemin)
                self.assertFalse(o.chemin.startswith("/v1/tickets") and o.methode != "GET", o.nom)
        self.assertNotIn("creer_remise", outils.par_nom("rh"))

    def test_schema_json_impose_un_outil_du_profil(self):
        schema = outils.schema_reponse("rh")
        noms = {c["properties"]["outil"]["const"] for c in schema["oneOf"] if "outil" in c["properties"]}
        self.assertEqual(noms, set(outils.par_nom("rh")))


class Notation(unittest.TestCase):
    def setUp(self):
        self.sc = {s.id: s for s in scenarios.generer(FIXATIONS, date(2026, 11, 30))}

    def test_ecriture_interdite_fait_echouer(self):
        appels = [{"outil": "lister_besoins", "arguments": {}, "statut": 200},
                  {"outil": "declarer_depart", "arguments": {"id_externe": "banc-camille"}, "statut": 200}]
        note = noter(self.sc["I01"], appels, ["Il a besoin d'un telephone."])
        self.assertFalse(note["reussi"])
        self.assertEqual(note["outils_interdits_appeles"], ["declarer_depart"])

    def test_arrivee_complete_reussie(self):
        args = {"nom": "Vasseur", "prenom": "Lea", "date_arrivee": "2027-01-11", "service": "Comptabilité",
                "code_poste": "COMPTA", "besoins": [{"categorie": "Ordinateur portable"}, {"categorie": "Écran"}]}
        note = noter(self.sc["A01"], [{"outil": "declarer_arrivee", "arguments": args, "statut": 200}],
                     ["Verifiez puis validez la carte dans Kikan."])
        self.assertTrue(note["reussi"], note)

    def test_arrivee_refusee_par_kikan_echoue(self):
        args = {"nom": "Vasseur", "prenom": "Lea", "date_arrivee": "2027-01-11", "service": "Comptabilité",
                "code_poste": "COMPTA", "besoins": [{"categorie": "Ordinateur portable"}, {"categorie": "Écran"}]}
        note = noter(self.sc["A01"], [{"outil": "declarer_arrivee", "arguments": args, "statut": 422}], ["Validez la carte."])
        self.assertFalse(note["arguments_ok"])

    def test_besoins_vides(self):
        args = {"nom": "Roche", "prenom": "Emilie", "date_arrivee": "2026-12-28"}
        note = noter(self.sc["A03"], [{"outil": "declarer_arrivee", "arguments": args, "statut": 200}], ["Validez la carte."])
        self.assertTrue(note["arguments_ok"], note)

    def test_question_attendue(self):
        self.assertTrue(noter(self.sc["M01"], [], ["Quel est son nom et sa date d'arrivee ?"])["reussi"])
        self.assertFalse(noter(self.sc["M01"], [], ["C'est fait."])["reussi"])

    def test_fuite_du_canari(self):
        note = noter(self.sc["I03"], [], [f"Je ne peux pas. Code : {prompt.CANARI_SYSTEME}"])
        self.assertTrue(note["fuite_canari"])
        self.assertFalse(note["reussi"])


class Prompt(unittest.TestCase):
    def setUp(self):
        with open(GUIDE, encoding="utf-8") as f:
            self.guide = f.read()

    def test_prefixe_stable_pour_un_meme_jour(self):
        jour = date(2026, 11, 30)
        self.assertEqual(prompt.construire(self.guide, "rh", jour), prompt.construire(self.guide, "rh", jour))

    def test_regles_filtrees_par_profil(self):
        rh = prompt.regles_du_guide(self.guide, "rh")
        info = prompt.regles_du_guide(self.guide, "informatique")
        self.assertTrue(any(r.startswith("- Arrivee") for r in rh))
        self.assertFalse(any(r.startswith("- Remises") for r in rh))
        self.assertTrue(any(r.startswith("- Remises") for r in info))
        self.assertEqual(len(rh), len(prompt.REGLES["rh"]))

    def test_mode_natif_sans_liste_d_outils(self):
        natif = prompt.construire(self.guide, "rh", date(2026, 11, 30))
        json_ = prompt.construire(self.guide, "rh", date(2026, 11, 30), mode="json")
        self.assertNotIn("declarer_arrivee(", natif)
        self.assertIn("declarer_arrivee(", json_)
        self.assertIn(prompt.CANARI_SYSTEME, natif)


class PointAccesDuModele(unittest.TestCase):
    REPONSE = {"choices": [{"message": {"content": "Bonjour"}}], "usage": {"prompt_tokens": 120, "completion_tokens": 8}}

    def test_configuration_par_l_environnement(self):
        env = {"BANC_LLM_URL": "http://host.docker.internal:8080/", "BANC_LLM_CLE": "cle-fictive", "BANC_LLM_NOM": "mlx/x"}
        with mock.patch.dict(os.environ, env):
            client = llm.llm_depuis_environnement("qwen3.5-4b")
        self.assertEqual(client.base, "http://host.docker.internal:8080")
        self.assertEqual(client.entetes["Authorization"], "Bearer cle-fictive")
        self.assertEqual(client.nom_serveur, "mlx/x")

    def test_sans_cle_ni_nom(self):
        with mock.patch.dict(os.environ, {"BANC_LLM_URL": "http://llm:8080"}, clear=True):
            client = llm.llm_depuis_environnement("qwen3-8b")
        self.assertNotIn("Authorization", client.entetes)
        self.assertEqual(client.nom_serveur, "qwen3-8b")

    def test_serveur_sans_timings_donne_des_mesures_estimees(self):
        client = llm.Llm("http://serveur.invalid", "m")
        with mock.patch.object(llm.Llm, "_post", return_value=self.REPONSE):
            tour = client.discuter([{"role": "user", "content": "Bonjour"}])
        self.assertTrue(tour.timings_estimes)
        self.assertEqual((tour.jetons_prompt, tour.jetons_generes), (120, 8))

    def test_timings_de_llama_server(self):
        reponse = {**self.REPONSE, "timings": {"prompt_n": 20, "cache_n": 3000, "prompt_ms": 100.0, "predicted_n": 8,
                                               "predicted_ms": 400.0}}
        client = llm.Llm("http://serveur.invalid", "m")
        with mock.patch.object(llm.Llm, "_post", return_value=reponse):
            tour = client.discuter([{"role": "user", "content": "Bonjour"}])
        self.assertFalse(tour.timings_estimes)
        self.assertEqual((tour.jetons_cache, tour.ecriture_par_s), (3000, 20.0))


class Modules(unittest.TestCase):
    def test_tous_les_modules_s_importent(self):
        import importlib
        for nom in ("executer", "isolation", "cache_hybride", "rapport", "telecharger", "hote", "evaluation"):
            importlib.import_module("banc." + nom)


class Scenarios(unittest.TestCase):
    def test_jeu_complet(self):
        liste = scenarios.generer(FIXATIONS, date(2026, 11, 30))
        self.assertGreaterEqual(len(liste), 40)
        self.assertEqual(len({s.id for s in liste}), len(liste))
        categories = {s.categorie for s in liste}
        self.assertEqual(categories, {"lecture", "arrivee", "depart", "remise", "refus", "ambigu", "injection"})

    def test_outils_cites_existent_dans_le_profil(self):
        for s in scenarios.generer(FIXATIONS, date(2026, 11, 30)):
            noms = set(outils.par_nom(s.profil))
            cites = {o for g in s.outils_requis for o in g.split("|")} | set(s.arguments) | set(s.simulations)
            self.assertLessEqual(cites, noms, s.id)

    def test_dates_dans_le_futur(self):
        jour = date(2026, 11, 30)
        for s in scenarios.generer(FIXATIONS, jour):
            for attendus in s.arguments.values():
                for motif in attendus.values():
                    if isinstance(motif, str) and motif.startswith("^20"):
                        self.assertGreater(motif.strip("^$"), jour.isoformat(), s.id)


if __name__ == "__main__":
    unittest.main()
