# Consignes Codex — ZenMonitor

Lire entièrement le README.md : c'est le cahier des charges et la source de vérité fonctionnelle.

## Obligations

- ZenMonitor reste en lecture seule vis-à-vis de Zendure. Le démon suit la télémétrie par souscription MQTT. Au démarrage uniquement, il peut effectuer un seul `GET /properties/report` local pour lire les SoC individuels par SN. Aucune relance HTTP lors des reconnexions MQTT, aucune commande de puissance, de calibration ou de configuration. Ne pas toucher à pvrouter.
- Développer en Python simple avec paho-mqtt, état JSON atomique, configuration TOML et systemd sous Mageia. Pas de Home Assistant, Docker, Snap, cloud ni autre plateforme.
- Déployer uniquement sur le serveur domotique Mageia 10, avec Python système et les dépendances RPM. Installer l’exécutable sous `/opt/zenmonitor/bin` sans environnement virtuel. Tenir `INSTALL.md` à jour.
- Commencer par inspecter le format et les unités des **vrais topics MQTT**. Ne pas supposer qu'ils ont les unités du JSON brut. Prévoir un mode observation sans émission.
- Suivre trois packs par SN, capacités nominales 50/60/60 Ah, capacités effectives configurables. Ne jamais inventer un SN.
- Intégrer le courant signé en Ah, l'énergie DC en Wh et les cycles EFC par pack ; les cycles initiaux sont configurables pour reprise de l'historique antérieur.
- Sur arrêt propre : enregistrer les SoC intégrés, SoC Zendure individuels, Ah/Wh, cycles et état de validité. Aussi checkpoints périodiques pour survivre aux crashs.
- Sur redémarrage avec SoC Zendure frais **inchangé** : reprendre le SoC intégré sauvegardé. Si le SoC Zendure individuel a **changé** : se recaler provisoirement dessus. Si la télémétrie manque : attendre sans extrapolation. Conserver les cycles en toute circonstance.
- Après une calibration **complète à 100 % confirmée**, recaler chaque pack à 100 % indépendamment, sans effacer Ah/Wh/cycles.
- Si une mesure est obsolète ou manque, afficher une qualité incertaine ; ne jamais compter une période inconnue ni publier un faux zéro.
- Exporter dans Domoticz via IDX configurés manuellement, sans écriture sur les topics de commande Zendure.
- Ne jamais committer IP locales, SN réels, secrets, états JSON, bases SQLite, captures privées ou config.toml ; créer config.example.toml et .gitignore.
- Avancer par petites étapes : observation, décodage, modèles/integrateur, persistance/reprise, calibration, cycles, publication, service systemd ; tests à chaque étape.

Le logiciel est un **outil de diagnostic**, pas une fonction de sécurité du BMS ni une nouvelle régulation énergétique. Ne pas ajouter de fonctionnalités ECS, Tempo ou gestion du groupe électrogène.
