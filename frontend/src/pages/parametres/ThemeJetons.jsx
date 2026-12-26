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
  etatWebhooks, hoteLisible, instantLisible, libellesEvenements, messageEchecDestinataire, messageErreurTest,
  peutTester, motifLisible, resultatTestLisible,
} from "../../evenementsSortants.js";
import { t } from "../../i18n.js";
import Glpi from "../Glpi.jsx";
import ParametresJetons from "../ParametresJetons.jsx";
import SourceEdr from "../SourceEdr.jsx";

// Theme « Jetons et assistant » : connecteur GLPI (import et export), jetons d'API donnes aux assistants externes,
// source d'inventaire et de vulnerabilites (EDR) et etat des evenements sortants (webhooks).


// Integrations : connecteur GLPI, jetons d'API et source EDR.
function Integrations({ setErr, setMsg }) {
  return (
    <>
      <Glpi setErr={setErr} setMsg={setMsg} />
      <ParametresJetons setErr={setErr} setMsg={setMsg} />
      <SourceEdr setErr={setErr} setMsg={setMsg} />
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
      title: t("jetons.theme.confirm_test_titre"),
      message: t("jetons.theme.confirm_test_msg"),
      confirmLabel: t("jetons.theme.confirm_test_btn"),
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
    return <MessageErreur>{t("jetons.theme.indisponible")}</MessageErreur>;
  }
  if (!etat) return <Loading label={t("jetons.theme.chargement")} />;

  const badge = etatWebhooks(etat.etat);
  const aucun = t("jetons.webhooks.instant_aucun");
  return (
    <>
      <CarteParametre titre={t("jetons.theme.carte_etat_titre")}
        aide={t("jetons.theme.carte_etat_aide")}>
        <ListeProprietes lignes={[
          [t("jetons.theme.carte_etat_titre"), <BadgeStatut ton={badge.ton}>{badge.libelle}</BadgeStatut>],
          [t("jetons.theme.destinataire"), hoteLisible(etat.hote) || aucun],
          [t("jetons.theme.secret"), etat.secret_defini ? t("jetons.theme.secret_defini") : t("jetons.theme.secret_non_defini")],
          [t("jetons.theme.evenements_envoyes"), libellesEvenements(etat.evenements).join(", ") || aucun],
          [t("jetons.theme.dernier_succes"), instantLisible(etat.dernier_succes)],
          [t("jetons.theme.dernier_echec"), etat.dernier_echec ? `${instantLisible(etat.dernier_echec)} (${motifLisible(etat.derniere_erreur)})` : aucun],
        ]} />
        {etat.etat === "en_echec" && <p role="status" className="k-encadre danger">{messageEchecDestinataire()}</p>}
      </CarteParametre>

      <CarteParametre titre={t("jetons.theme.depuis_demarrage", { depuis: instantLisible(etat.depuis) })}>
        <ListeProprietes lignes={[
          [t("jetons.theme.envoyes"), etat.envoyes],
          [t("jetons.theme.echecs_definitifs"), etat.echecs_definitifs],
          [t("jetons.theme.abandonnes"), etat.abandonnes],
          [t("jetons.theme.en_attente"), t("jetons.theme.file_sur", { file: etat.file, max: etat.file_max })],
        ]} />
      </CarteParametre>

      <CarteParametre titre={t("jetons.theme.essayer_titre")} aide={t("jetons.theme.essayer_aide")}>
        <div className="k-rangee">
          <Bouton onClick={essayer} disabled={occupe || !peutTester(etat.etat)}>{t("jetons.theme.essayer_btn")}</Bouton>
        </div>
        <p role="status" className="muted">{resultat}</p>
      </CarteParametre>

      <CarteParametre titre={t("jetons.theme.regler_titre")}>
        <p>
          {t("jetons.theme.regler_1")}<code>KIKAN_WEBHOOK_*</code>{t("jetons.theme.regler_2")}<code>docs/WEBHOOKS.md</code>{t("jetons.theme.regler_3")}
        </p>
        <p className="muted">
          {t("jetons.theme.regler_note")}
        </p>
        {etat.motif_desactivation && <p>{t("jetons.theme.motif", { motif: etat.motif_desactivation })}</p>}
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
