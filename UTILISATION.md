# Utiliser ZenMonitor sur le serveur domotique Mageia 10

Consulter [INSTALL.md](INSTALL.md) pour les dépendances RPM, la construction
de l'exécutable, l'installation sous `/opt` et les mises à jour du service.
Les commandes d'exploitation ci-dessous s'exécutent sur le serveur.

Pour ajouter un capteur, consulter la [liste complète des mesures par batterie](PARAMETRES.md#mesures-par-batterie)
ou les [mesures globales](PARAMETRES.md#mesures-globales). La même référence
recense les [options TOML et leurs valeurs par défaut](PARAMETRES.md#réglages-toml)
et les [commandes disponibles](PARAMETRES.md#commandes-disponibles).

Dans `/etc/zenmonitor/config.toml`, renseigner l'hôte MQTT, le SN de l'appareil et les SN
des trois packs. Vérifier localement la correspondance avec les capacités
50/60/60 Ah. Les alias ne déterminent jamais l'identité d'un pack.
Le programme refuse de démarrer avec les identifiants entre chevrons.
Configurer `monitor.solarflow_host` avec le nom ou l'adresse du SolarFlow
(sans schéma ni chemin) pour lire ses trois SoC au démarrage. Sans ce
paramètre, le démon attend les SoC individuels MQTT.

**Important pour la première utilisation** — aucune publication de SoC
individuel n'est apparue lors de la première observation. Avec la configuration
d'exemple, activer la lecture HTTP ou configurer un champ `fields.soc` vérifié
pour pouvoir commencer l'intégration. L'adresse du broker et celle du
SolarFlow sont deux paramètres distincts.

## Observer et rejouer

```sh
sudo -u zenmonitor /opt/zenmonitor/bin/zenmonitor -c /etc/zenmonitor/config.toml check
umask 077
mkdir -p captures
sudo -u zenmonitor /opt/zenmonitor/bin/zenmonitor -c /etc/zenmonitor/config.toml observe --seconds 600 > captures/essai.jsonl
```

`check` valide la structure hors ligne. `observe` s'abonne à `Zendure/#`
et écrit sur la sortie standard les propriétés numériques des capteurs
configurés, avec alias, temps monotone relatif et indicateur de rétention.
Il ne lit ni HTTP ni l'état, et ne publie rien. Sans `--seconds`, arrêter
avec Ctrl+C. Les captures restent privées, même sans les SN.

Pour relire une capture depuis les sources, utiliser
`./dist/zenmonitor -c config.example.toml replay captures/essai.jsonl` avec
les mêmes alias et champs que lors de la capture. Adapter une copie du
fichier exemple si nécessaire.

`replay` lit ce format JSONL en mémoire, sans réseau ni état persistant.
Il affiche les diagnostics à la fin de la capture. Un événement
`{"t":42,"event":"disconnect"}` interrompt l'intégration.
Pour un essai reproductible sans appareil, utiliser les commandes suivantes
depuis le dépôt après construction avec `/usr/bin/python3 build.py`. Le champ `socLevel` sert uniquement à cette simulation.

```sh
mkdir -p captures
sed 's/^# soc =/soc =/' config.example.toml > captures/test.toml
cat > captures/test.jsonl <<'JSONL'
{"t":0,"name":"interne","field":"socLevel","payload":"55","retain":false}
{"t":0,"name":"interne","field":"batcur","payload":"10","retain":false}
{"t":36,"name":"interne","field":"batcur","payload":"0","retain":false}
JSONL
./dist/zenmonitor -c captures/test.toml replay captures/test.jsonl
```

Le pack interne doit afficher 55,2 % et 0,1 Ah de charge. Les deux autres
packs restent en attente.

## Exécuter le démon

```sh
sudo systemctl start zenmonitor.service
sudo journalctl -u zenmonitor.service -n 30 --no-pager
sudo -u zenmonitor /opt/zenmonitor/bin/zenmonitor -c /etc/zenmonitor/config.toml status
```

Le chemin `state_file` est relatif au répertoire de travail ou absolu.
`status` affiche les diagnostics à la date Unix du dernier enregistrement.
Les âges sont ceux de cet instantané. Le champ `clean` indique si l'arrêt
était propre. Un verrou exclut deux écrivains utilisant le même état.
Ne pas lancer une seconde instance du service avec un autre fichier.

Au démarrage, le démon tente au plus un GET local de `/properties/report`
avant la connexion MQTT. Il vérifie le temps Unix du rapport quand il est
présent (tolérance de cinq secondes en plus du délai HTTP). Il ne lit que
les SoC individuels pour la reprise. Un échec laisse les packs concernés
en attente d'un SoC MQTT frais. La reconnexion MQTT ne relance pas le GET.
Un SoC BMS identique préserve le comptage. Un changement réinitialise
provisoirement les Ah restants. Les compteurs cumulés survivent aux deux cas.

### Lire les interruptions dans status

Quand le courant expire, `soc` disparaît des mesures courantes et `quality`
passe à `uncertain`. Pour retrouver la dernière estimation et identifier
les périodes écartées, consulter les champs suivants pour chaque alias.
Les dates sont en secondes Unix et les âges se rapportent à l'instantané.

| Champ | Signification |
|---|---|
| `last_soc`, `last_soc_date`, `soc_age_s` | Dernière estimation, instant de calcul et âge. La date peut manquer pour une ancienne sauvegarde. |
| `last_soc_bms`, `last_soc_bms_date`, `soc_bms_age_s`, `soc_bms_source` | Dernier SoC individuel, date, âge et origine (`http` au démarrage ou `mqtt`). |
| `last_current_A`, `last_current_date`, `current_age_s` | Dernier courant signé, date et âge. |
| `last_temperature_C`, `last_temperature_date`, `temperature_age_s` | Dernière température maximale du pack en °C, date et âge. |
| `integrated_s`, `charging_s`, `discharging_s` | Secondes intégrées, dont celles à courant positif et négatif. Un courant nul mesuré ne contribue qu'au total. |
| `gap_count`, `gap_s`, `gap_active` | Nombre d'interruptions, secondes écartées y compris l'interruption en cours, indicateur d'interruption ouverte. |
| `last_gap` | Interruption en cours ou dernière terminée. Contient le dernier courant valide, sa date `started`, la cause, la durée observée et, après reprise, la date `ended`. |

Une interruption commence au dernier courant utilisable si le suivant
arrive trop tard (`timeout`), est illisible (`invalid`) ou si MQTT se
déconnecte (`disconnect`). Par exemple, avec une limite de 60 s, deux
courants espacés de 80 s font écarter 80 s. Le premier courant de retour
ferme l'interruption. Le suivant permet de reprendre le comptage.
La qualité reste incertaine après une perte de continuité.

L'attente avant le premier courant exploitable ne crée aucune interruption.
Une interruption ouverte survit aux checkpoints et aux redémarrages.
Seules les secondes observées par le démon sont cumulées, sans compter
le temps d'arrêt. Ces compteurs ne distinguent pas une veille silencieuse
d'une panne de télémétrie. Les recalages préservent les durées acquises.

```sh
sudo journalctl -u zenmonitor --since yesterday -o short-iso -g 'interruption'
```

### Mesures et limites

- Le courant signé en A, la puissance rapportée, les tensions de cellule en V
  et le SoC global sont décodés selon les observations. Les messages retenus
  sont ignorés par le calcul. Un courant brut comme `65502` est rejeté.
- Dans `[fields]`, les valeurs sont les suffixes des topics individuels,
  à l'exception de `calibration`, propriété globale. Vérifier chaque nom
  et unité avant activation. La tension de pack suit `valeur × voltage_scale`
  et la température suit `valeur + temperature_offset`. Sans tension
  vérifiée, la puissance DC calculée et les Wh restent absents. Aucune
  tension n'est déduite de la puissance rapportée.
- Deux courants successifs valides délimitent un intervalle. Le courant
  précédent est maintenu sur cet intervalle. En cas de dépassement de
  `max_hold_seconds` ou de déconnexion, tout l'intervalle est écarté.
  Les 60 s de l'exemple restent à valider sur une durée plus longue.
  Aucun temps sans mesure n'est ajouté au démarrage ou à l'arrêt.
- Les changements de tension découpent l'intervalle pour le calcul des Wh.
  Si la tension manque ou expire sur une partie, les Wh de tout l'intervalle
  sont écartés. Le rendement agit sur les Ah restants en charge, jamais sur
  les flux physiques. Les mesures globales agrégées exigent les trois packs.
- Le SoC intégré peut dépasser les bornes en cas de dérive. Sa qualité passe
  alors à `uncertain`. Les compteurs ne sont pas écrêtés. Les indicateurs
  `cycles_quality` et `energy_quality` conservent la trace des trous.
- Pour chaque pack, le recalage automatique exige une séquence de calibration
  1 puis 0, deux SoC MQTT à 100 % espacés d'au moins `confirmation_seconds`
  pendant cette séquence, un dernier SoC récent et un courant final frais
  de valeur absolue inférieure ou égale à `end_current_A`. Les seuils de
  l'exemple sont provisoires. Une seule publication à 100 % ne suffit pas.

### Persistance et reprise de l'historique

`state.json` contient les trois états par SN, les derniers diagnostics,
le dernier recalage et les 50 derniers événements de chaque pack.
L'écriture se fait par fichier temporaire, synchronisation et remplacement
atomique, toutes les 60 s par défaut et à l'arrêt sur SIGINT ou SIGTERM.
`state.json.bak` contient la version précédente. Une copie de secours
rechargée ou un arrêt brutal entraîne une qualité incertaine. Si les deux
fichiers sont illisibles, le démarrage échoue. Sauvegarder ces fichiers
privés avant toute intervention manuelle.

Pour chaque batterie, renseigner dans `initial_cycles_efc` les cycles
antérieurs à la mise en service de ZenMonitor. Par défaut, les cumuls
d'Ah chargés et déchargés démarrent à zéro, indépendamment de ces cycles.
Les champs facultatifs `initial_charged_Ah` et `initial_discharged_Ah`
restent disponibles pour reprendre un historique en Ah. Modifier une
valeur initiale préserve les flux mesurés par ZenMonitor.

Une nouvelle capacité effective conserve les Ah physiques et les EFC acquis. Seuls les
nouveaux flux utilisent le nouveau dénominateur pour le cumul des EFC.
Un changement de SN exige une reprise manuelle des données.

À l'arrêt, un recalage de diagnostic local est possible pour un pack déjà
initialisé. Il fixe l'estimation à 100 %, consigne le motif et laisse la
qualité `uncalibrated`. Les règles habituelles de reprise du BMS continuent
de s'appliquer. Cette commande n'a aucun accès réseau.

```sh
sudo systemctl stop zenmonitor.service
sudo -u zenmonitor /opt/zenmonitor/bin/zenmonitor -c /etc/zenmonitor/config.toml full interne --reason "Charge complète vérifiée manuellement"
```

### Domoticz

#### Comparaison des SoC et transition depuis HTTP

Dans `[domoticz.idx]`, chaque colonne correspond à un capteur distinct par
batterie. Les numéros ci-dessous sont ceux de la simulation. Les trois
premiers IDX de SoC intégré conservent leur affectation d'origine.

| Alias | `soc` (%) | `soc_bms` (%) | `delta_soc` (points) | `voltage_V` (V) | `power_W` (W) | `delta_mV` (mV) |
|---|---:|---:|---:|---:|---:|---:|
| interne | 90001 | 90008 | 90011 | 90014 | 90017 | 90020 |
| extension_a | 90003 | 90009 | 90012 | 90015 | 90018 | 90021 |
| extension_b | 90004 | 90010 | 90013 | 90016 | 90019 | 90022 |

- `soc` suit le comptage ZenMonitor quand le courant est frais. `soc_bms`
  provient du GET unique de démarrage, puis du champ MQTT individuel configuré.
  Sans renouvellement, le SoC Zendure expire après `soc_fresh_seconds`
  (900 s par défaut). Le capteur texte `soc_bms_quality` indique `fresh`,
  `stale` ou `missing`. L'écart `delta_soc` vaut `soc − soc_bms` uniquement
  quand les deux valeurs sont disponibles. Les champs historiques `last_*`
  restent locaux.
- `power_W` donne la puissance DC signée du pack, positive en charge et
  négative en décharge. À 48,2 V et −3,4 A, ZenMonitor publie −164 W.
  Si la tension ou le courant manque ou expire, l'envoi est suspendu.
  Domoticz peut alors conserver la dernière puissance. Le champ facultatif
  `reported_W` reprend la puissance MQTT `power` non signée de Zendure.
- `delta_mV` nécessite deux extrêmes de cellule frais et cohérents pour
  le même SN. La conversion est `(maxVol − minVol) × 1000` pour les
  valeurs MQTT observées en volts.

La tension MQTT `totalVol` du pack interne a été observée à `48.20` V.
Pour une ancienne installation, activer les deux lignes suivantes
dans la section `[fields]` existante. Elles sont actives dans l'exemple.

```toml
voltage = "totalVol"
voltage_scale = 1.0
```

Le démon publie `48.2` pour cette mesure lorsque l'IDX `voltage_V` est
configuré et la publication activée. Il attend les tensions de chaque
extension séparément. Si `socLevel` ou `totalVol` est désactivé, le démon
signale la première valeur numérique non retenue du champ par alias à
chaque démarrage. Pour les repérer dans le journal, utiliser la commande suivante.

```sh
sudo journalctl -u zenmonitor -o short-iso -g 'MQTT (socLevel|totalVol) observé'
```

Le SoC individuel MQTT reste à confirmer pendant une variation naturelle.
Pour un SoC vérifié en pourcentage, utiliser `soc = "socLevel"`.
Les noms sont à adapter si `observe` révèle un autre suffixe.

Comparer les résultats en simulation avant de basculer chaque mesure.
Conserver le lecteur HTTP existant pour les mesures manquantes ou trop
rares. Avant de réutiliser un IDX, vérifier l'unité et arrêter l'ancien
envoi pour ce seul IDX afin d'éviter deux sources concurrentes.

#### Températures des batteries

Chaque capteur `temperature_C` reçoit le maximum `maxTemp` du pack
correspondant. `hyperTmp` concerne le SolarFlow. La première observation
MQTT de `292.1` est compatible avec le format Zendure déjà divisé par dix.
En appliquant le décalage du cahier des charges, on obtient 19,0 °C.
Vérifier cette conversion avec une mesure de référence du même pack si
le firmware ou la passerelle change.

Dans la section `[fields]` existante, activer les deux paramètres suivants.

```toml
temperature = "maxTemp"
temperature_offset = -273.1
```

Dans `[domoticz.idx]`, associer `interne.temperature_C`,
`extension_a.temperature_C` et `extension_b.temperature_C` à trois
capteurs distincts en °C. Les IDX 90028, 90029 et 90030 de l'exemple
servent à la simulation. La publication attend un message non retenu
pour chaque pack et cesse dès que la température dépasse
`max_hold_seconds` en ancienneté. Les autres mesures ne la rafraîchissent
pas. Domoticz peut conserver sa dernière valeur. Pour suivre son âge,
associer `temperature_age_s` à un IDX supplémentaire ou utiliser `status`.

#### Simulation et choix des IDX

Pour simuler les publications du démon, modifier les deux options dans
la section existante de `/etc/zenmonitor/config.toml`, avant `[domoticz.idx]`.

```toml
[domoticz]
enabled = false
debug = true
```

Après installation de la version qui prend en charge `debug`, contrôler
la configuration, redémarrer le service et suivre les messages.

```sh
sudo -u zenmonitor /opt/zenmonitor/bin/zenmonitor -c /etc/zenmonitor/config.toml check
sudo systemctl restart zenmonitor.service
sudo journalctl -fu zenmonitor.service -o cat
```

Exemple de ligne pour le compteur EFC de la batterie interne avec l'IDX fictif
du fichier exemple et une valeur simulée de 152,378 cycles.

```text
DEBUG domoticz/in {"idx": 90005, "nvalue": 0, "svalue": "152.38"}
```

| `enabled` | `debug` | Comportement du démon |
|---|---|---|
| `false` | `false` | Aucune publication, aucune trace des messages Domoticz. |
| `false` | `true` | Simulation dans le journal uniquement, IDX fictifs acceptés. |
| `true` | `false` | Publication réelle. |
| `true` | `true` | Publication réelle et trace de chaque tentative dans le journal. |

La simulation applique les mêmes seuils, délais et rappels par IDX qu'un
envoi réussi. Elle ne modifie ni les calculs ni les sauvegardes. Une
mesure indisponible ne génère aucune ligne. La trace d'une tentative
ne confirme pas la réception par Domoticz. Si `debug` est absent, il vaut
`false`.

La publication est désactivée par défaut. Créer manuellement les capteurs
personnalisés numériques et les capteurs texte pour les qualités. Remplacer
ou supprimer chaque IDX d'exemple avant d'activer `domoticz.enabled`.
Chaque ligne de `[domoticz.idx]` active une seule mesure. Ne référencer
que des périphériques de diagnostic. Pour chaque valeur susceptible de
périmer, prévoir aussi sa qualité ou son âge, car Domoticz peut conserver
la dernière valeur publiée.

L'exemple prévoit trois capteurs numériques distincts en unité `EFC`.
Pour chaque batterie, `cycles_efc` additionne l'historique `initial_cycles_efc`
et les cycles mesurés par ZenMonitor. La puissance globale reste calculée
dans les diagnostics locaux, sans IDX dans l'exemple.

#### Autres capteurs disponibles

| Pour suivre… | Clés à ajouter dans `[domoticz.idx]` |
|---|---|
| [Les transferts entre batteries](PARAMETRES.md#courant-puissance-température-et-cellules) | `"interne.current_A"`, `"extension_a.current_A"`, `"extension_b.current_A"`, `"global.power_W"` |
| [La dispersion des SoC](PARAMETRES.md#mesures-globales) | `"global.spread"`, `"global.soc"`, `"global.delta_soc"` |
| [Les interruptions de mesure](PARAMETRES.md#fraîcheur-et-interruptions) | `"interne.current_age_s"`, `"interne.gap_count"`, `"interne.gap_s"` |
| [Le débit de charge et l'énergie](PARAMETRES.md#charge-énergie-et-cycles) | `"interne.discharged_Ah"`, `"interne.discharged_Wh"`, `"interne.energy_quality"` |

Remplacer `interne` par l'alias voulu. Consulter la
[référence complète](PARAMETRES.md) pour les 110 affectations possibles,
les [seuils et arrondis MQTT](PARAMETRES.md#règles-de-publication) et les
[champs réservés à l'affichage local](PARAMETRES.md#affichage-local-et-historique).

## Validation hors production

Depuis les sources, avec Python système et les paquets indiqués dans
[INSTALL.md](INSTALL.md), lancer les tests unitaires hors réseau.
Le second test est facultatif et utilise un Mosquitto temporaire sur la
boucle locale. Le réserver à une machine de test.

```sh
/usr/bin/python3 -m unittest -v
/usr/bin/python3 -m tests.integration
```
