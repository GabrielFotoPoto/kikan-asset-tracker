/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Mistral, Mistral AI).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */

import { useEffect, useState } from "react";
import { api } from "../../api.js";
import { useConfirm } from "../../components/ConfirmDialog.jsx";
import { ListeProprietes } from "../../components/Reglages.jsx";
import { Loading, MessageErreur } from "../../components/State.jsx";
import BadgeStatut from "../../components/charte/BadgeStatut.jsx";
import Bouton from "../../components/charte/Bouton.jsx";
import CarteParametre from "../../components/parametres/CarteParametre.jsx";
import {
  MESSAGE_ECHEC_DESTINATAIRE, etatWebhooks, hoteLisible, instantLisible, libellesEvenements, messageErreurTest,
  peutTester, motifLisible, resultatTestLisible,
} from "../../evenementsSortants.js";
import Glpi from "../Glpi.jsx";
import ParametresJetons from "../ParametresJetons.jsx";

// Theme « Jetons et assistant » : connecteur GLPI (import et export), jetons d'API donnes aux assistants externes et
// etat des evenements sortants (webhooks).


// Integrations : connecteur GLPI et jetons d'API.
function Integrations({ setErr, setMsg }) {
  return (
    <>
      <Glpi setErr={setErr} setMsg={setMsg} />
      <ParametresJetons setErr={setErr} setMsg={setMsg} />
    </>
  );
}

// Evenements sortants (webhooks) : lecture seule. Le reglage (URL, secret, liste blanche) vit dans le fichier
// d'environnement ; l'ecran ne montre que l'etat renvoye par le serveur, reserve au role informatique comme tout le
// parametrage, et n'offre qu'une action : l'envoi d'un evenement de test.
function EvenementsSortants() {
  const confirm = useConfirm();
  const [etat, setEtat] = useState(null);
  const [indisponible, setIndisponible] = useState(false);
  const [occupe, setOccupe] = useState(false);
  const [resultat, setResultat] = useState("");

  useEffect(() => {
    api.get("/webhooks/etat").then(setEtat).catch(() => setIndisponible(true));
  }, []);

  const essayer = async () => {
    const ok = await confirm({
      title: "Envoyer un événement de test ?",
      message: "Un événement « test » signé part vers le destinataire configuré. Il ne contient aucune donnée réelle.",
      confirmLabel: "Envoyer le test",
    });
    if (!ok) return;
    setOccupe(true);
    setResultat("");
    try {
      setResultat(resultatTestLisible(await api.post("/webhooks/test", {})));
      // Les compteurs et le dernier envoi changent : l'etat est relu (sans effet de bord : la lecture ne fait rien).
      api.get("/webhooks/etat").then(setEtat).catch(() => {});
    } catch (ex) {
      setResultat(messageErreurTest(ex.status));   // message sans detail technique
    } finally {
      setOccupe(false);
    }
  };

  if (indisponible) {
    return <MessageErreur>État des événements sortants indisponible pour le moment. Réessayez plus tard.</MessageErreur>;
  }
  if (!etat) return <Loading label="Chargement de l'état des événements sortants" />;

  const badge = etatWebhooks(etat.etat);
  return (
    <>
      <CarteParametre titre="État"
        aide="Kikan prévient un autre outil quand une remise est signée, une restitution signée ou un départ déclaré. Réglage par l'administrateur système (fichier d'environnement) : cet écran ne modifie rien.">
        <ListeProprietes lignes={[
          ["État", <BadgeStatut ton={badge.ton}>{badge.libelle}</BadgeStatut>],
          ["Destinataire", hoteLisible(etat.hote) || "Aucun"],
          ["Secret de signature", etat.secret_defini ? "Défini" : "Non défini"],
          ["Événements envoyés", libellesEvenements(etat.evenements).join(", ") || "Aucun"],
          ["Dernier envoi réussi", instantLisible(etat.dernier_succes)],
          ["Dernier échec", etat.dernier_echec ? `${instantLisible(etat.dernier_echec)} (${motifLisible(etat.derniere_erreur)})` : "Aucun"],
        ]} />
        {etat.etat === "en_echec" && <p role="status" className="k-encadre danger">{MESSAGE_ECHEC_DESTINATAIRE}</p>}
      </CarteParametre>

      <CarteParametre titre={`Depuis le démarrage de Kikan (${instantLisible(etat.depuis)})`}>
        <ListeProprietes lignes={[
          ["Envoyés", etat.envoyes],
          ["Échecs définitifs", etat.echecs_definitifs],
          ["Abandonnés (file pleine)", etat.abandonnes],
          ["En attente", `${etat.file} sur ${etat.file_max}`],
        ]} />
      </CarteParametre>

      <CarteParametre titre="Essayer" aide="Envoie un événement « test » signé au destinataire. Il ne contient aucune donnée réelle.">
        <div className="k-rangee">
          <Bouton onClick={essayer} disabled={occupe || !peutTester(etat.etat)}>Envoyer un événement de test</Bouton>
        </div>
        <p role="status" className="muted">{resultat}</p>
      </CarteParametre>

      <CarteParametre titre="Comment le régler">
        <p>
          Le réglage se fait par les variables <code>KIKAN_WEBHOOK_*</code> du fichier d'environnement, puis un redémarrage
          de Kikan (voir <code>docs/WEBHOOKS.md</code>).
        </p>
        <p className="muted">
          Les événements ne sont pas rejoués après un redémarrage ou une panne : prévoir un rattrapage par l'API.
        </p>
        {etat.motif_desactivation && <p>Motif : {etat.motif_desactivation}</p>}
      </CarteParametre>
    </>
  );
}

// Contenu du theme pour une section ; cle = parametre d'adresse ?onglet=.
export default function ThemeJetons({ cle, setErr, setMsg }) {
  switch (cle) {
    case "integrations": return <Integrations setErr={setErr} setMsg={setMsg} />;
    case "evenements-sortants": return <EvenementsSortants />;
    default: return null;
  }
}
