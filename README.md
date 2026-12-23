# ZenMonitor — cahier des charges

**[Version 1.0.0](CHANGELOG.md)** · [Installation sur Mageia 10](INSTALL.md) · [Guide d'utilisation](UTILISATION.md)

Projet de démon Python de surveillance **strictement passive** de trois batteries Zendure (SolarFlow 2400 AC+ avec sa batterie intégrée et deux AB3000L), avec publication des diagnostics dans Domoticz.

**[Référence des paramètres et capteurs Domoticz](PARAMETRES.md)** — [34 mesures par batterie](PARAMETRES.md#mesures-par-batterie), [8 mesures globales](PARAMETRES.md#mesures-globales) et [réglages TOML](PARAMETRES.md#réglages-toml).

Le [rapport d'observation MQTT](OBSERVATION_MQTT.md) détaille les unités vérifiées. L'exemple décode `totalVol` MQTT directement en volts. Le SoC individuel MQTT et le statut de calibration restent désactivés en attendant confirmation.

## 1. Objectifs et contraintes

- Exploiter les publications MQTT locales déjà accessibles dans Mosquitto, sans solliciter le firmware Zendure par des lectures HTTP répétitives.
- Calculer par intégration coulombmétrique un SoC **indépendant pour chacun des trois packs**, comparer ce SoC à celui annoncé par Zendure et relever les différences de charge entre packs.
- Intégrer séparément les Ah et les Wh entrants/sortants, les cycles complets équivalents, la puissance DC et les données de température et de cellules.
- Publier des valeurs de diagnostic dans Domoticz à cadence réduite ; l'historisation Grafana existante en bénéficiera.
- **Ne jamais piloter Zendure** : aucune écriture de commande HTTP ou MQTT, aucune modification du HEMS, des ACL, de Mosquitto ou de pvrouter. ZenMonitor ne doit pas être une dépendance de la régulation.
- Conception KISS : Python, paho-mqtt, état JSON, configuration TOML, service systemd sous Mageia Linux. Pas de Home Assistant, Docker, Node-RED, Snap, ni cloud.
- Aucun identifiant réel d'appareil, adresse privée ou mot de passe dans le dépôt public. Les secrets, captures réelles, instantanés et configurations personnelles doivent rester hors Git.

Documentation de référence : https://github.com/Zendure/zenSDK et https://github.com/Zendure/zenSDK/blob/main/docs/en_properties.md . Attention : les schémas Zendure ont déjà changé sans documentation (firmware 2.0.4 vers 2.0.5). Observer les messages réels d'abord.

## 2. Architecture et acquisition

- ZenMonitor est un **client observateur** du broker existant, PAS un proxy placé au milieu de la liaison Zendure–Domoticz.
- S'abonner aux topics appropriés sous Zendure/# ; déterminer les topics exacts et leurs unités sur de vrais échantillons avant codage.
- Les données peuvent être publiées propriété par propriété ; ne pas supposer que le broker fournit le JSON complet packData[].
- Chaque pack est identifié **exclusivement par son SN**, jamais par sa position dans un tableau. Les SN réels seront saisis en configuration locale et jamais commités.
- Capacité nominale batterie intégrée : 50 Ah / 2400 Wh. Deux AB3000L : 60 Ah / 2880 Wh chacune. Capacités effective et nominale configurables par pack (170 Ah et 8160 Wh au total avant vieillissement).
- Les topics MQTT peuvent fournir des valeurs **déjà converties**. Documenter les unités avant toute intégration.
- Ne pas supposer de messages périodiques : après des firmwares récents, un même état peut ne pas être republié. Ignorer les paquets retained périmés comme déclencheurs de nouvelle intégration.
- Au démarrage du démon, **un seul `GET /properties/report` local** est autorisé pour lire les SoC des trois packs en une requête. Utiliser l'adresse configurée localement et un délai d'attente borné. Aucune nouvelle tentative, interrogation périodique ou lecture HTTP à la reconnexion MQTT.
- Le mode observation reste limité à la souscription MQTT. Une vérification manuelle ponctuelle par `GET /properties/report` reste autorisée pour contrôler les unités.

Champs du JSON brut utiles : packData[].sn, socLevel, batcur, totalVol, power, state, maxTemp, minVol, maxVol, softVersion ; au niveau appareil : packNum, electricLevel, packState, socStatus.

Décodage des champs BRUTS (ne pas refaire une conversion déjà réalisée côté MQTT) :

- batcur : entier 16 bits en complément à deux, en dixièmes d'ampère. signed = raw si raw < 32768 sinon raw - 65536 ; I_A = signed / 10. Positif = charge ; négatif = décharge. Exemple : 65522 = -1,4 A.
- totalVol : tension du pack, les exemples observés correspondent à une unité de 0,01 V.
- maxTemp : (brut - 2731) / 10, en °C.
- minVol et maxVol : tension cellule en 0,01 V ; delta_cellule_mV = (maxVol - minVol) * 10.
- power : généralement non signé ; puissance signée indépendante estimée par U_pack * I_pack.
- state : 0 veille ; 1 charge ; 2 décharge.
- socStatus : 1 calibration en cours ; 0 hors calibration.
- Ne pas déduire le signe d'un courant depuis power ni la présence de flux DC depuis la puissance AC globale. Des transferts entre packs peuvent exister à puissance AC nulle.

## 3. SoC indépendant par comptage des coulombs

Pour chaque pack, maintenir un état persistant indépendant : charge_remaining_Ah, soc_est_percent, capacité effective, dernier courant et dernier horodatage valides, qualité de l'estimation.

- delta_Ah = I_A * delta_seconds / 3600.
- charge_remaining_Ah += delta_Ah.
- soc_est_percent = 100 * charge_remaining_Ah / effective_capacity_Ah.
- Ne pas arrondir les états internes. Rendement coulombique configurable, initialement 1,00 ; ne pas appliquer un rendement AC à une mesure de courant DC.
- delta_Wh = U_V * I_A * delta_seconds / 3600, uniquement quand courant, tension et durée sont valides.
- Garder des cumuls indépendants Ah_en_charge, Ah_en_décharge, Wh_en_charge et Wh_en_décharge.
- Durées déterminées avec une horloge monotone en fonctionnement ; horodatages civils conservés pour historique. Définir une règle explicite d'intégration entre changements de courant. Un courant inchangé et un flux MQTT défaillant sont deux situations différentes.
- Au-delà d'un délai configurable sans donnée assez fraîche (max_hold_seconds), **arrêter l'extrapolation** et signaler un trou de télémétrie. Ne pas inventer une énergie consommée pendant une interruption ou lors d'un redémarrage.
- Mesurer par pack le temps intégré, dont charge et décharge, et le nombre et la durée des interruptions. Journaliser début, motif, dernier courant valide et fin. En veille, conserver dans `status` les dernières estimations et mesures datées en les distinguant des données fraîches.
- Qualité de l'estimation : uncalibrated (basée provisoirement sur le BMS Zendure), valid (recalage à pleine charge confirmée puis intégration continue), uncertain (perte de mesure, interruption, incohérence). La qualité est suivie par pack.

Ne **jamais** écraser continuellement le SoC intégré avec socLevel : l'objectif est précisément d'observer les écarts entre ces deux estimations.

## 4. Persistance — arrêt et redémarrage (exigence utilisateur)

### À l'arrêt du démon

Lors d'un SIGTERM/SIGINT, sauvegarder atomiquement dans `state.json`, pour **chaque SN** :

- SoC estimé, Ah restants et capacité effective ;
- **dernier SoC socLevel fourni par Zendure**, avec son horodatage et son statut de fraîcheur ;
- dernière mesure de courant, tension, timestamps et état de qualité ;
- cumuls Ah/Wh, compteurs de cycles, initialisations historiques et dates de recalage.

Faire aussi des checkpoints périodiques (perte brutale d'alimentation possible). La sauvegarde en arrêt propre ne suffit pas. Ne jamais intégrer artificiellement des secondes sans mesures.

### Au démarrage et au redémarrage

Dans la réponse au GET de démarrage, associer chaque `packData[].socLevel` à son `sn`. Accepter uniquement un SoC frais de 0 à 100 % pour un SN configuré et présent une seule fois. Ne jamais substituer le SoC global `electricLevel` au SoC individuel.

Si la lecture échoue ou reste incomplète, attendre un `socLevel` MQTT frais pour les seuls packs concernés, sans extrapolation. Un ancien message retenu ne prouve pas le SoC actuel. Appliquer la décision de reprise une seule fois par pack. Une réponse HTTP tardive ne doit pas écraser un SoC MQTT frais déjà reçu.

Au premier démarrage sans sauvegarde, initialiser provisoirement le SoC et les Ah restants de chaque pack à partir de son SoC frais et de sa capacité effective, avec la qualité `uncalibrated`. L'intégration attend des mesures MQTT valides.

En présence d'une sauvegarde, comparer le SoC Zendure frais à celui sauvegardé **pack par pack** :

1. **Si identique** : reprendre le SoC coulombmétrique et les Ah restants sauvegardés, sans les recaler sur Zendure.
2. **Si différent** : initialiser **provisoirement** le SoC et les Ah restants du pack depuis le nouveau SoC Zendure, avec statut uncalibrated/uncertain et trace du recalage.
3. **Si inconnu** : conserver le snapshot sans intégration, marquer uncertain et attendre les données.

Ne remettre à zéro ni les Ah/Wh cumulés ni les cycles dans aucun de ces cas.

Le SoC BMS étant arrondi au pourcentage, l'égalité ne prouve pas l'absence de changement pendant l'arrêt. En cas d'interruption longue, reprendre selon la règle ci-dessus mais marquer la continuité comme uncertain : ne pas inventer de précision.

Même logique après un crash à partir du dernier checkpoint cohérent.

## 5. Recalage après calibration à 100 % (exigence utilisateur)

Détecter l'entrée et la sortie de calibration à l'aide de socStatus, sans jamais déclencher la calibration depuis ZenMonitor.

**Après une calibration complète aboutie à 100 %**, recaler individuellement à :

- charge_remaining_Ah = effective_capacity_Ah ;
- soc_est_percent = 100 ;
- qualité valid ;
- cause, date, preuves du recalage consignées dans `state.json`.

Exiger des informations concordantes pour chaque pack concerné : état de calibration puis fin, données individuelles fraîches et SoC de pack à 100 %, si possible courant final compatible avec une fin de charge. Le seul SoC global electricLevel=100, ou un 100 % fugitif, ne suffit pas.

Si des observations manquent, ne pas forcer le recalage ; journaliser l'incertitude. Permettre un recalage manuel traçable pour le diagnostic. **Un recalage ne remet jamais les cycles ni les cumuls Ah/Wh à zéro.**

## 6. Compteur de cycles indépendant par pack (exigence utilisateur)

Compter les **cycles équivalents complets (EFC)** en intégrant les Ah de charge et décharge propres à chaque pack, pas en comptant les mises à 100 % ni les cycles globaux Zendure.

Pour chaque intervalle valide :

- charged_Ah += max(delta_Ah, 0)
- discharged_Ah += max(-delta_Ah, 0)
- delta_EFC = abs(delta_Ah) / (2 * effective_capacity_Ah)
- EFC_monitoring += delta_EFC
- cycles_total = initial_cycles_efc + EFC_monitoring

Exposer également EFC_discharge = discharged_Ah / effective_capacity_Ah pour diagnostic. Ces valeurs sont des estimations de débit de charge, pas une mesure automatique du SoH. Les échanges d'énergie entre packs comptent pour chacun des packs concernés.

**Le fichier config.toml permet par SN : initial_cycles_efc, nominal_capacity_Ah, effective_capacity_Ah**, ainsi que des cumuls historiques Ah_en_charge/Ah_en_décharge facultatifs (initialement 0). Les valeurs des cycles initiaux **seront calculées séparément à partir de l'historique déjà disponible puis renseignées ultérieurement**.

- Séparer explicitement cycles historiques initiaux et cycles accumulés par ZenMonitor.
- Une modification des paramètres initiaux ne doit pas doubler les cycles déjà enregistrés dans `state.json` : définir une règle claire de réconciliation et de migration.
- En cas de changement de capacité effective, conserver les Ah physiques et le compteur EFC déjà acquis ; normaliser les flux futurs à la nouvelle capacité et journaliser le changement.
- Les trous de mesure entraînent une incertitude sur le nombre réel de cycles.

## 7. Export Domoticz et diagnostic

Chaque pack dispose de deux IDX distincts pour le SoC intégré et le SoC Zendure. Leur écart en points utilise uniquement des données disponibles ensemble. Voir le [guide de transition depuis les lectures HTTP](UTILISATION.md#comparaison-des-soc-et-transition-depuis-http).

Par pack, prévoir au minimum : SoC intégré, SoC Zendure, écart en points, courant signé A, tension V, puissance DC signée W, température °C, tensions cellule min/max et écart mV, état charge/décharge/veille, Ah/Wh cumulés, cycles EFC, qualité de la mesure et âge de la dernière donnée.

Au niveau global : SoC pondéré par capacité effective, somme des puissances DC signées, dispersion des SoC indépendants, différence avec electricLevel Zendure, présence des packs, statut de calibration et état de la télémétrie.

- Publication vers domoticz/in via messages de mise à jour des IDX configurés manuellement ; ne pas créer d'équipements Domoticz automatiquement.
- [Simulation Domoticz](UTILISATION.md#domoticz) avec `enabled = false` et `debug = true`. Journaliser les messages retenus par les règles de publication sans appeler MQTT pour les envoyer.
- Ne publier que sur variation significative ou rappel périodique (300 s par défaut), sans arrondir l'intégrateur interne.
- Ne pas remplacer une donnée absente par zéro. Publier ou afficher l'état de validité.
- Ne pas multiplier inutilement les périphériques : sorties activables par groupe de mesures.
- Ne pas modifier le câblage, les règles ni le fonctionnement du pvrouter existant.

## 8. Livrables Codex et validation

1. Phase initiale **observation / diagnostic** des topics MQTT et unités, avec rapport avant implémentation.
2. Implémentation testable en modules pour décodage, intégration, persistance JSON et publication Domoticz.
3. config.example.toml avec trois packs fictifs et IDX fictifs, fichier réel config.toml ignoré par Git ; .gitignore strict.
4. Service systemd sur le serveur domotique Mageia 10, exécutable sous `/opt/zenmonitor/bin`, Python système et paquets RPM. Dépendances et déploiement dans `INSTALL.md`, journaux dans journald.
5. Tests unitaires et lecteur de captures MQTT anonymisées **hors broker de production**.

Cas de test obligatoires : +10 A pendant 1 h sur 50 Ah = +20 points ; -10 A pendant 1 h sur 60 Ah = -16,67 points ; courants opposés entre packs ; charge interne à puissance AC nulle ; messages retenus, non périodiques et obsolètes ; packs permutés ; sauvegarde/reprise avec SoC Zendure égal puis différent ; arrêt brutal ; calibration complète 100 % ; pas de remise à zéro ou double comptage des cycles au recalage ou au redémarrage ; changement de capacité ; publication Domoticz parcimonieuse.

Pour la lecture de démarrage, simuler hors réseau une réponse complète avec packs permutés, une réponse partielle, un délai dépassé et une réponse tardive après réception MQTT. Vérifier la reprise indépendante par SN, la limite d'une requête par démarrage et l'absence de requête à la reconnexion MQTT.

**Succès = trois SoC individuels indépendants, persistants et auditables, des cycles EFC conservés par pack et aucun impact sur la régulation de la maison.**
