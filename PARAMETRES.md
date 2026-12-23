# ZenMonitor — paramètres et mesures disponibles

Le [fichier exemple](config.example.toml) propose une sélection de capteurs.
Le démon accepte **34 mesures par batterie et 8 mesures globales**, soit
110 affectations possibles pour trois batteries. Chaque ligne de
`[domoticz.idx]` sélectionne une mesure pour un seul appareil Domoticz.

- [Ajouter un capteur](#ajouter-un-capteur)
- [Mesures par batterie](#mesures-par-batterie) · [Mesures globales](#mesures-globales)
- [Affichage local et historique](#affichage-local-et-historique)
- [Réglages TOML](#réglages-toml) · [Règles de publication](#règles-de-publication)
- [Commandes disponibles](#commandes-disponibles)

## Ajouter un capteur

Pour repérer les transferts entre batteries, afficher les trois courants
signés et la puissance DC totale. Pour vérifier si une courbe figée
correspond à un silence MQTT, ajouter l'âge du courant et le temps écarté
du pack concerné.

Exemple autonome de **simulation**. Les numéros ci-dessous sont fictifs.
Dans une configuration existante, reprendre uniquement les clés utiles,
remplacer les numéros et éviter de répéter les en-têtes ou les clés.

```toml
[domoticz]
enabled = false
debug = true

[domoticz.idx]
"interne.current_A" = 90001
"extension_a.current_A" = 90002
"extension_b.current_A" = 90003
"global.power_W" = 90004
"interne.current_age_s" = 90005
"interne.gap_s" = 90006
```

1. Dans `/etc/zenmonitor/config.toml`, utiliser le nom de la section
   `[packs.<alias>]` ou le mot réservé `global` avant le point.
   Conserver les guillemets autour de la clé entière et respecter la casse.
2. Choisir un capteur texte pour les qualités, numérique pour les autres
   valeurs. Choisir un capteur acceptant les valeurs négatives pour les
   courants, puissances signées et écarts de SoC.
3. Pour chaque mesure, inscrire un IDX entier positif, unique et déjà créé
   dans Domoticz. Commenter toute ligne en attente avec `#`. Les IDX
   90001 à 90030 sont refusés quand `enabled = true`.
4. Vérifier la configuration puis redémarrer le service pour l'appliquer.
   Le redémarrage suit les [règles de reprise du SoC](UTILISATION.md#exécuter-le-démon).

```sh
sudo -u zenmonitor /opt/zenmonitor/bin/zenmonitor -c /etc/zenmonitor/config.toml check &&
sudo systemctl restart zenmonitor.service
sudo journalctl -fu zenmonitor.service -o cat
```

Avec `debug = true`, les messages retenus apparaissent dans le journal.
**Le réglage `enabled` vaut pour tous les IDX.** Passer à `false` suspend
tous les envois réels. Laisser `true` avec `debug = true` conserve les
envois et ajoute la trace des tentatives.

## Mesures par batterie

Utiliser la clé de la première colonne après l'alias, par exemple
`"extension_b.discharged_Wh"`. Chaque pack est identifié par son SN.
Les unités indiquées sont celles des sorties. Les mesures instantanées
absentes ou périmées sont omises. Domoticz peut encore afficher l'ancienne
valeur. Les compteurs, eux, restent consultables après interruption.

### SoC et qualité

| Clé | Unité ou type | Interprétation et disponibilité |
|---|---|---|
| `soc` | % | SoC intégré à partir des Ah restants et de la capacité effective. Requiert une initialisation et un courant frais. |
| `soc_bms` | % | SoC individuel Zendure frais, lu au démarrage par HTTP ou reçu par MQTT. |
| `delta_soc` | points | `soc − soc_bms` quand les deux existent. Une valeur positive indique que ZenMonitor estime davantage de charge. |
| `quality` | texte | Qualité du SoC intégré. `uncalibrated` pour une estimation provisoire, `valid` après calibration confirmée et suivi continu, `uncertain` en cas de doute ou d'attente. |
| `soc_bms_quality` | texte | `fresh` si la mesure Zendure est utilisable, `stale` si seule une ancienne valeur est connue, `missing` en l'absence de valeur connue. |

Un retour du courant peut rendre `soc` disponible avec la qualité
`uncertain`. L'intégration reprend sans reconstituer le flux manquant.

### Courant, puissance, température et cellules

| Clé | Unité ou type | Interprétation et disponibilité |
|---|---|---|
| `current_A` | A | Courant signé `batcur`. Positif en charge, négatif en décharge. |
| `voltage_V` | V | Tension totale du pack, après application de `voltage_scale`. |
| `power_W` | W | **Puissance DC signée** calculée avec `voltage_V × current_A`. Les deux mesures du même pack doivent être fraîches. |
| `reported_W` | W | Valeur MQTT `power` de Zendure. Elle peut rester positive pendant la décharge. |
| `temperature_C` | °C | Température maximale du pack, après application de `temperature_offset`. |
| `state` | code | État MQTT individuel si configuré. 0 veille, 1 charge, 2 décharge. |
| `min_V` | V | Tension de la cellule la plus basse, issue de `minVol`. |
| `max_V` | V | Tension de la cellule la plus haute, issue de `maxVol`. |
| `delta_mV` | mV | `1000 × (max_V − min_V)` avant arrondi, avec deux mesures fraîches et un maximum supérieur ou égal au minimum. |

**Pour suivre la décharge, choisir `power_W`.** À 48,2 V et −3,4 A,
la valeur publiée est −164 W. Si Zendure fournit simultanément 165 W,
`reported_W` publie 165 W. Les deux peuvent être suivies sur deux IDX
distincts. Si la tension expire, la puissance signée devient indisponible.

### Charge, énergie et cycles

| Clé | Unité ou type | Interprétation et disponibilité |
|---|---|---|
| `charged_Ah` | Ah | Charge physique entrée, historique `initial_charged_Ah` inclus. |
| `discharged_Ah` | Ah | Charge physique sortie, comptée positivement, historique `initial_discharged_Ah` inclus. |
| `charged_Wh` | Wh | Énergie DC entrée pendant les intervalles couverts par des tensions valides. |
| `discharged_Wh` | Wh | Énergie DC sortie pendant les intervalles couverts, comptée positivement. |
| `initial_efc` | EFC | Base historique configurée dans `initial_cycles_efc`. |
| `monitoring_efc` | EFC | Cycles mesurés par ZenMonitor. Chaque intervalle ajoute la valeur absolue des Ah divisée par deux fois la capacité effective du moment. |
| `cycles_efc` | EFC | Total des cycles équivalents complets, `initial_efc + monitoring_efc`. |
| `discharge_efc` | EFC | `discharged_Ah` divisé par la capacité effective actuelle. Ce rapport peut changer si la capacité est modifiée. |
| `cycles_quality` | texte | `valid` si le suivi est actif, avec au moins un intervalle compté et aucune interruption enregistrée du comptage des cycles. Sinon `uncertain`. |
| `energy_quality` | texte | `valid` si le suivi est actif avec une tension fraîche, au moins un intervalle d'énergie mesuré et aucun trou enregistré. Sinon `uncertain`. |

Les Ah et les EFC apparaissent après le premier intervalle valide de durée
positive, ou avant pour les compteurs disposant d'une base historique non
nulle. Les Wh attendent un premier intervalle entièrement couvert.
Une calibration à 100 % préserve les cumuls et les traces des pertes de mesure.

### Fraîcheur et interruptions

| Clé | Unité | Interprétation |
|---|---|---|
| `age_s` | s | Âge de la dernière mesure valide du pack, tous champs confondus. |
| `current_age_s` | s | Âge du dernier courant valide. Une nouvelle température ne le remet pas à zéro. |
| `temperature_age_s` | s | Âge de la dernière température valide. |
| `soc_age_s` | s | Temps depuis la dernière initialisation, intégration ou correction datée du SoC estimé. |
| `soc_bms_age_s` | s | Temps depuis le dernier SoC individuel Zendure valide. |
| `gap_count` | nombre | Interruptions détectées après le début du suivi du courant, y compris celle en cours. |
| `gap_s` | s | Temps cumulé écarté depuis le dernier courant de chaque interruption, hors temps d'arrêt du démon. |
| `integrated_s` | s | Durée cumulée des intervalles de courant valides, y compris à courant nul. |
| `charging_s` | s | Part de la durée intégrée à courant positif. |
| `discharging_s` | s | Part de la durée intégrée à courant négatif. |

Les âges nécessitent un horodatage connu. Les durées de suivi et les
interruptions sont cumulées depuis la mise en service de ces compteurs.
Une différence entre `integrated_s` et la somme `charging_s + discharging_s`
correspond au temps intégré à courant nul. Une veille silencieuse peut
contribuer à `gap_s`.

## Mesures globales

Les clés suivantes sont complètes. Utiliser par exemple
`"global.spread"` pour surveiller la dispersion des SoC indépendants.

| Clé complète | Unité ou type | Interprétation et disponibilité |
|---|---|---|
| `global.soc` | % | SoC intégré pondéré par les capacités effectives, si les trois SoC sont disponibles. |
| `global.soc_bms` | % | SoC global `electricLevel` reçu par MQTT. Il peut différer des SoC individuels. |
| `global.delta_soc` | points | `global.soc − global.soc_bms` si les deux sont disponibles. |
| `global.spread` | points | Plus grand SoC intégré moins le plus petit, sur les trois packs. |
| `global.power_W` | W | Somme des trois puissances DC signées, si elles sont toutes disponibles. Des transferts entre packs peuvent se compenser. |
| `global.present` | nombre | De 0 à 3 packs ayant au moins une donnée fraîche. Une température seule suffit pour compter un pack. |
| `global.quality` | texte | Qualité la plus défavorable des trois estimations. Priorité à `uncertain`, puis `uncalibrated`, puis `valid`. |
| `global.calibration` | code | Statut MQTT frais si configuré. 1 pendant la calibration, 0 hors calibration. Un retour à 0 ne prouve pas sa réussite. |

## Affichage local et historique

La commande `status` lit le dernier instantané. Le champ `date` donne
son heure Unix, `clean` indique si la sauvegarde correspond à un arrêt
propre et `diagnostics` contient les alias et `global`. Un checkpoint du
démon actif porte normalement `clean = false`. Les âges se rapportent à
la date de l'instantané.

Les champs ci-dessous sont **réservés à l'affichage local**. Les utiliser
dans `[domoticz.idx]` provoque une erreur de validation.

| Champs par alias | Contenu |
|---|---|
| `last_soc`, `last_soc_date` | Estimation mémorisée et date du calcul si connue, même en veille. |
| `last_soc_bms`, `last_soc_bms_date`, `soc_bms_source` | Dernier SoC Zendure, date et source `http` ou `mqtt`. |
| `last_current_A`, `last_current_date` | Dernier courant signé et date de réception. |
| `last_temperature_C`, `last_temperature_date` | Dernière température et date de réception. |
| `gap_active` | Booléen indiquant une interruption ouverte. |
| `last_gap` | Interruption ouverte ou dernière terminée. Contient `started`, `current_A`, `cause` (`timeout`, `invalid` ou `disconnect`), `elapsed_s` et, après reprise, `ended`. |

Le fichier privé `state.json` contient en plus les états par SN,
notamment la capacité effective `capacity`, les Ah restants `remaining`,
le dernier recalage `last_reset` et les événements `changes`.
Voir le [guide de persistance](UTILISATION.md#persistance-et-reprise-de-lhistorique).

## Réglages TOML

Les valeurs par défaut ci-dessous s'appliquent quand une clé est absente.
Le [fichier exemple](config.example.toml) active explicitement certains
champs facultatifs. Dans le TOML, utiliser un point pour les décimales
et les booléens `true` et `false` sans guillemets.

### Connexion au broker — `[mqtt]`

| Paramètre | Défaut | Rôle |
|---|---|---|
| `host` | obligatoire | Nom ou adresse du broker MQTT. Utiliser `"localhost"` si le broker est sur le serveur du démon. |
| `port` | `1883` | Port TCP entier de 1 à 65535. |
| `device` | obligatoire | SN du SolarFlow pour les mesures globales, distinct des trois SN de batterie. |
| `username` | absent | Utilisateur MQTT si le broker demande une authentification. |
| `password` | absent | Mot de passe utilisé avec `username`. Le conserver dans le fichier privé. |

Le démon s'abonne à `Zendure/#` en QoS 0. Le mode observation est passif.
Les messages retenus apparaissent dans les captures et sont ignorés par le calcul.

### Suivi et reprise — `[monitor]`

| Paramètre | Défaut | Rôle |
|---|---|---|
| `solarflow_host` | `""` | Nom ou adresse locale du SolarFlow, sans schéma ni chemin. Vide, le démon attend les SoC MQTT. Renseigné, il effectue un seul GET de `/properties/report` au démarrage pour les SoC par SN. |
| `http_timeout` | `4` s | Délai d'attente de la lecture HTTP. Aucune relance lors des reconnexions MQTT. |
| `state_file` | `"/var/lib/zenmonitor/state.json"` | Fichier JSON persistant. Utiliser un chemin absolu sous systemd. |
| `checkpoint_seconds` | `60` s | Période entre les sauvegardes, en plus de l'arrêt propre. |
| `max_hold_seconds` | `60` s | Fraîcheur des mesures autres que le SoC Zendure. Si deux courants sont plus espacés, tout l'intervalle est écarté. Sert aussi à repérer une longue interruption au redémarrage. |
| `soc_fresh_seconds` | `900` s | Fraîcheur du SoC Zendure individuel ou global et contrôle de l'ancienneté du SoC sauvegardé à la reprise. |
| `efficiency` | `1.0` | Rendement coulombique compris entre 0 exclu et 1 inclus. Agit sur les Ah restants en charge, sans modifier les cumuls physiques ni les EFC. |
| `confirmation_seconds` | `30` s | Durée minimale entre deux observations MQTT individuelles à 100 % pendant la calibration. |
| `end_current_A` | `2.0` A | Valeur absolue maximale du courant final frais admise pour confirmer une pleine charge. |

Les délais et le seuil de courant doivent être strictement positifs.
Le recalage automatique exige aussi la transition de calibration de 1 à 0,
un SoC individuel toujours à 100 % et suffisamment récent au regard des
deux limites de fraîcheur. ZenMonitor ne déclenche aucune calibration.

### Champs MQTT facultatifs — `[fields]`

Omettre un champ désactive son décodage. Pour la tension et la température,
renseigner ou retirer ensemble le nom du champ et son coefficient.
Indiquer seulement le suffixe du topic. Les réglages individuels s'appliquent
aux trois packs, chacun avec ses propres données.

| Paramètre | Exemple | Rôle et limites après conversion |
|---|---|---|
| `soc` | `"socLevel"` | SoC individuel de 0 à 100 %. Vérifier sa présence sur MQTT. |
| `voltage` | `"totalVol"` | Tension du pack de 1 à 100 V. |
| `voltage_scale` | `1.0` | Multiplicateur positif. La valeur MQTT observée `48.20` est déjà en volts. |
| `temperature` | `"maxTemp"` | Température du pack de −60 à 120 °C. |
| `temperature_offset` | `-273.1` | Décalage ajouté à la valeur reçue. Le format observé `292.1` donne 19 °C selon la convention Zendure. Conversion à confirmer avec une mesure simultanée. |
| `state` | `"state"` | État individuel, entier de 0 à 2. Vérifier le suffixe et les codes avant activation. |
| `calibration` | `"socStatus"` | Seul champ configurable au niveau appareil. Valeurs entières 0 ou 1. Vérifier les transitions avant activation. |

Le décodeur reconnaît directement les champs individuels `batcur`
(−200 à 200 A), `power` (0 à 10 000 W), `minVol` et `maxVol`
(0,1 à 5 V), ainsi que le champ global `electricLevel` (0 à 100 %).
Les limites sont celles du décodeur. Une valeur illisible ou hors plage
invalide la mesure. Voir les [observations MQTT](OBSERVATION_MQTT.md)
pour distinguer les unités MQTT de celles du JSON brut.

### Batterie — `[packs.<alias>]`

Déclarer exactement trois sections, par exemple `[packs.interne]`,
`[packs.extension_a]` et `[packs.extension_b]`. Un alias accepte les
lettres ASCII, les chiffres, le tiret et le trait de soulignement.
Le mot `global` est réservé. Les SN doivent être distincts. Remplacer
les identifiants entre chevrons avant de lancer le service.

| Paramètre | Défaut | Rôle |
|---|---|---|
| `sn` | obligatoire | SN réel de la batterie. Il sert à reconnaître le pack sur MQTT, dans le rapport HTTP et dans la sauvegarde. |
| `nominal_capacity_Ah` | obligatoire | Capacité de référence en Ah. 50 pour l'interne, 60 pour chaque extension. |
| `effective_capacity_Ah` | obligatoire | Capacité en Ah utilisée pour le SoC, sa pondération et les nouveaux EFC. |
| `initial_cycles_efc` | `0` | EFC acquis avant ZenMonitor. |
| `initial_charged_Ah` | `0` | Ah chargés avant ZenMonitor. |
| `initial_discharged_Ah` | `0` | Ah déchargés avant ZenMonitor. |

Les capacités doivent être positives et les bases historiques positives
ou nulles. Les trois bases sont indépendantes. Corriger l'une d'elles
remplace sa valeur initiale tout en préservant les cumuls mesurés.

### Publication — `[domoticz]` et `[domoticz.idx]`

| Paramètre | Défaut | Rôle |
|---|---|---|
| `enabled` | `false` | Active les envois réels pour tous les IDX configurés. |
| `debug` | `false` | Journalise les messages retenus. Avec `enabled = false`, permet de simuler les envois. |
| `min_interval_seconds` | `10` s | Délai minimal entre deux envois pour un même IDX, même si la mesure varie. |
| `reminder_seconds` | `300` s | Délai de rappel pour une valeur toujours disponible, même inchangée. Le délai minimal reste applicable. |
| `idx` | table vide | Ouvrir la sous-section `[domoticz.idx]` après les quatre options ci-dessus pour associer les clés aux IDX. |

Les deux délais sont strictement positifs. Une clé de sortie dans
`[domoticz.idx]` ne suffit pas à activer le champ MQTT correspondant.
Par exemple, `"interne.state"` requiert aussi le réglage `fields.state`.

## Règles de publication

ZenMonitor publie sur `domoticz/in` en QoS 0 sans rétention. Le premier
envoi d'une mesure disponible est immédiat au prochain passage du
démon. Une déconnexion efface la mémoire des derniers envois. Le tableau
ci-dessous résume les variations qui déclenchent un nouvel envoi après
le délai minimal. Ces règles sont fixes et communes aux trois batteries.

| Mesures | Variation prise en compte |
|---|---|
| SoC, écarts, dispersion, tensions et température | Changement de la valeur arrondie au dixième. |
| Puissances et écart des cellules en mV | Changement de la valeur arrondie à l'unité. |
| Tous les EFC | Changement de la valeur arrondie au centième. |
| Cumuls en Ah | Écart d'au moins 0,01 Ah. |
| Âges et durées en secondes | Écart d'au moins 60 s. |
| Courant et cumuls en Wh | Écart d'au moins 0,1 A ou 0,1 Wh. |
| États, nombres entiers et qualités | Changement de valeur. |

Les seuils sont comparés au dernier envoi du même IDX. Les arrondis
concernent uniquement les messages MQTT et leur simulation. Une mesure
périmée est omise même si le rappel est arrivé à échéance.

## Commandes disponibles

Utiliser la forme `zenmonitor -c FICHIER COMMANDE`.
L'option `-c` ou `--config` précède la commande. Par défaut, le programme
lit `config.toml` dans le répertoire courant. Utiliser `-h` ou `--help`
pour l'aide générale ou après une commande pour ses options.

| Commande | Effet |
|---|---|
| `--version` | Affiche la version de ZenMonitor sans ouvrir la configuration ni contacter le réseau. |
| `check` | Valide la configuration, les routes et les IDX hors ligne. Ne vérifie ni les données reçues ni l'existence des capteurs dans Domoticz. |
| `run` | Lance le démon. Sur le serveur, systemd exécute cette commande. |
| `status` | Affiche le dernier instantané local sans accès réseau. |
| `observe [--seconds N]` | Écoute MQTT sans envoi et écrit du JSONL avec les alias. Durée entière en secondes, jusqu'à interruption si omise. |
| `replay FICHIER` | Rejoue une capture JSONL en mémoire, sans réseau ni modification de l'état persistant. |
| `full ALIAS --reason "motif"` | Démon arrêté, recale localement un pack initialisé à 100 %, consigne le motif et laisse la qualité `uncalibrated`. Préserve les cumuls. |

Voir les [exemples d'exploitation](UTILISATION.md) et les
[commandes d'installation](INSTALL.md).
