# Utiliser ZenMonitor sur le serveur domotique Mageia 10

Consulter [INSTALL.md](INSTALL.md) pour les dépendances RPM, la construction
de l'exécutable, l'installation sous `/opt` et les mises à jour du service.
Les commandes d'exploitation ci-dessous s'exécutent sur le serveur.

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
DEBUG domoticz/in {"idx": 90005, "nvalue": 0, "svalue": "152.378"}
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

| Portée | Clés disponibles après le point |
|---|---|
| Alias ou `global` | `soc`, `soc_bms`, `delta_soc`, `power_W`, `quality` |
| Alias uniquement | `current_A`, `voltage_V`, `reported_W`, `temperature_C`, `state`, `min_V`, `max_V`, `delta_mV`, `age_s`, `current_age_s` |
| Compteurs d'un alias | `charged_Ah`, `discharged_Ah`, `charged_Wh`, `discharged_Wh`, `cycles_efc`, `initial_efc`, `monitoring_efc`, `discharge_efc`, `cycles_quality`, `energy_quality` |
| `global` uniquement | `present` (nombre de packs avec une donnée fraîche), `spread`, `calibration` |

La seule destination est `domoticz/in`, en QoS 0 sans rétention. Les
valeurs indisponibles sont omises. Le délai minimal et le rappel périodique
s'appliquent par IDX. Les seuils de variation sont définis dans
`zenmonitor/domoticz.py`. Le formatage de sortie laisse le calcul intact.

## Validation hors production

Depuis les sources, avec Python système et les paquets indiqués dans
[INSTALL.md](INSTALL.md), lancer les tests unitaires hors réseau.
Le second test est facultatif et utilise un Mosquitto temporaire sur la
boucle locale. Le réserver à une machine de test.

```sh
/usr/bin/python3 -m unittest -v
/usr/bin/python3 -m tests.integration
```
