# ZenMonitor 1.0.0 — 23 décembre 2026

Première version numérotée du démon de diagnostic pour un SolarFlow 2400 AC+
et deux extensions AB3000L. ZenMonitor observe les mesures locales et
n'envoie aucune commande à Zendure.

## Suivi des batteries

- Comparaison du SoC intégré avec le SoC Zendure pour chaque numéro de série.
- Puissance DC signée en watts, positive en charge et négative en décharge.
  La puissance non signée fournie par Zendure reste accessible séparément.
- Température maximale, écart entre cellules, cumuls en Ah et Wh et cycles
  équivalents complets par batterie.
- Durée des mesures valides, interruptions de télémétrie et dernières valeurs
  connues en veille. Aucun flux ajouté pendant les périodes inconnues.
- Sauvegardes atomiques, reprise par batterie et recalage après confirmation
  d'une calibration complète à 100 %.

## Exploitation

- Publication MQTT vers les IDX Domoticz choisis, avec simulation et arrondis.
- Commandes de diagnostic hors ligne, observation MQTT passive et rejeu
  de captures anonymisées. Affichage de la version avec `zenmonitor --version`.
- Archive pour Mageia 10 avec exécutable Python, unité systemd, exemple
  de configuration et documentation. Paho reste fourni par le système.

## Mise à jour depuis la version sans numéro

Sauvegarder et conserver la configuration privée et le répertoire d'état.
Les anciens cumuls sont repris. Les nouvelles durées commencent à la mise
à jour. Pour les puissances signées, utiliser `power_W` à la place de
`reported_W` avec les mêmes IDX et activer la tension en volts.

Les champs MQTT dépendent du firmware. Vérifier les unités de température
et la présence des SoC individuels et du statut de calibration sur le site.
En l'absence de SoC individuels MQTT, configurer la lecture HTTP unique
au démarrage. Aucun nouvel appel HTTP lors des reconnexions.
