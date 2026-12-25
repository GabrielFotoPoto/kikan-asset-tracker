### Sécurité

- Lecture du dossier de sécurité d'un ticket à l'écran (`GET /tickets/{id}/securite`) tracée par `audit_lecture` : refus `503` sans renvoyer de champ si le journal et la file d'attente sont indisponibles ; l'écran du ticket reste affiché avec un message clair (FR/EN) dans la section sécurité.
- Lectures `/v1` d'état et réglages des connecteurs (`_lecture_connecteur`, sans donnée personnelle ni secret) passées sur `audit_lecture(..., perte_admise=True)` : réponse servie dans le délai borné (2 s au lieu d'une attente longue) avec comptage de la trace perdue si le journal et la file sont verrouillés.
