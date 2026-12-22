/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 * Licence GPLv3 (voir LICENSE).
 */

// Audit en deux parties (CI) : KIKAN_A11Y_PARTIE=1 ou 2 n'audite qu'un ecran sur deux, avec ses deux themes et ses sondes ;
// vide, tout le catalogue. L'alternance repartit les ecrans longs entre les parties. Couverture : ../verifier_parties.mjs.
export function ecransDeLaPartie(ecrans, partie = process.env.KIKAN_A11Y_PARTIE || "") {
  if (partie === "") return ecrans;
  if (partie !== "1" && partie !== "2") throw new Error(`KIKAN_A11Y_PARTIE : 1 ou 2 attendu, recu ${partie}`);
  return ecrans.filter((_, rang) => rang % 2 === Number(partie) - 1);
}
