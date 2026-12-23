# Installer ZenMonitor sur le serveur domotique Mageia 10

Toutes les commandes d'installation sont destinées au **serveur domotique**.
Le poste de développement n'a besoin d'aucun service. ZenMonitor utilise le
Python système et les paquets RPM de Mageia, sans environnement virtuel.

## Dépendances

| Usage | Paquet Mageia 10 | Rôle |
|---|---|---|
| Exécution et construction | `python3` | Python ≥ 3.11. La bibliothèque standard fournit notamment `tomllib`, `json`, `http.client`, `fcntl` et `zipapp`. |
| Client MQTT | `python3-paho-mqtt` | Seule bibliothèque Python externe. Version ≥ 2.1 et < 3, API de callbacks v2. Le catalogue Core Release de Mageia 10 propose la version 2.1.0. |
| Service et journaux | `systemd` | `systemctl`, `systemd-analyze`, `journalctl`. |
| Installation | `coreutils`, `shadow-utils`, `util-linux` | Commandes `install`, `useradd` et `nologin`. |
| Administration | `sudo` | Les exemples supposent un compte autorisé à administrer le serveur. |
| Test d'intégration facultatif | `mosquitto` | Uniquement pour le test sur un broker temporaire, hors production. |

Le démon se connecte au broker MQTT existant. L'installation ne nécessite
aucune modification de Mosquitto, de ses ACL, de pvrouter ou de Zendure.
Domoticz est facultatif. Aucun serveur SQL ni outil de compilation n'est requis.

Sur le serveur, installer les dépendances Python puis vérifier leur accès
avec l'interpréteur utilisé par le service.

```sh
sudo urpmi python3 python3-paho-mqtt
rpm -q python3 python3-paho-mqtt systemd coreutils shadow-utils util-linux
/usr/bin/python3 -I -c 'import sys, tomllib, zipapp, paho.mqtt.client as mqtt; from importlib.metadata import version; print(sys.version, version("paho-mqtt"), mqtt.CallbackAPIVersion.VERSION2)'
```

Si le paquet MQTT manque, vérifier les médias Core de Mageia 10 avec
`urpmq -f python3-paho-mqtt`. La plage de versions attendue figure aussi
dans `requirements.txt`. Aucune installation Python avec pip n'est nécessaire.

## Préparer l'exécutable

Avec l'archive de distribution et son fichier de contrôle dans un répertoire
vide, vérifier l'intégrité puis extraire les fichiers avant l'installation.

```sh
sha256sum -c zenmonitor-1.0.0-mageia10.tar.gz.sha256 &&
tar -xzf zenmonitor-1.0.0-mageia10.tar.gz &&
./dist/zenmonitor --version
```

Le résultat attendu est `ZenMonitor 1.0.0`. Continuer avec la première
installation ou la mise à jour. Pour vérifier la version déjà installée,
utiliser `/opt/zenmonitor/bin/zenmonitor --version` à partir de la version 1.0.0.

### Construction depuis les sources

Depuis la racine des sources, avec un compte ordinaire, construire et
vérifier l'archive Python exécutable. Ces commandes restent hors réseau.

```sh
/usr/bin/python3 -m unittest -v
/usr/bin/python3 build.py
./dist/zenmonitor -c config.example.toml check
```

L'option `/usr/bin/python3 build.py --release` construit aussi la distribution
et son fichier SHA-256 dans `dist/`. Le paquet ne contient que les fichiers
explicitement listés dans `build.py`. Le seul TOML inclus est `config.example.toml`.

L'exécutable contient les modules de ZenMonitor uniquement. Il appelle
`/usr/bin/python3 -I` et charge Paho depuis le système. Si la construction
a lieu ailleurs, seuls `dist/zenmonitor`, `config.example.toml` et
`systemd/zenmonitor.service` sont à transférer sur le serveur, en conservant
ces chemins relatifs. Ne pas transférer de captures ni d'état de test.

## Première installation

| Chemin sur le serveur | Contenu |
|---|---|
| `/opt/zenmonitor/bin/zenmonitor` | Exécutable appartenant à root |
| `/etc/zenmonitor/config.toml` | Configuration privée, propriétaire root, groupe zenmonitor, mode 0640 |
| `/var/lib/zenmonitor/` | État, sauvegarde et verrou, répertoire privé créé par systemd |
| `/etc/systemd/system/zenmonitor.service` | Unité systemd |

Exécuter les commandes suivantes sur le serveur depuis le répertoire
contenant les trois fichiers. Créer le compte de service une seule fois.
La copie conditionnelle préserve une configuration existante.

```sh
id zenmonitor >/dev/null 2>&1 || sudo useradd --system --user-group --no-create-home --home-dir /var/lib/zenmonitor --shell /usr/sbin/nologin zenmonitor
sudo install -d -o root -g root -m 0755 /opt/zenmonitor/bin
sudo install -o root -g root -m 0755 dist/zenmonitor /opt/zenmonitor/bin/zenmonitor
sudo install -d -o root -g zenmonitor -m 0750 /etc/zenmonitor
if ! sudo test -e /etc/zenmonitor/config.toml; then
    sudo install -o root -g zenmonitor -m 0640 config.example.toml /etc/zenmonitor/config.toml
fi
sudo install -o root -g root -m 0644 systemd/zenmonitor.service /etc/systemd/system/zenmonitor.service
sudoedit /etc/zenmonitor/config.toml
```

Renseigner l'hôte MQTT, le SN de l'appareil et les trois SN réels. Vérifier
l'affectation des capacités 50/60/60 Ah. Activer `monitor.solarflow_host`
pour l'unique lecture des SoC au démarrage si les SoC individuels MQTT
ne sont pas disponibles. Conserver le chemin absolu de `state_file`.
Laisser Domoticz désactivé tant que les IDX n'ont pas été remplacés.
Voir le [guide d'utilisation](UTILISATION.md) pour les champs et unités.

## Vérifier et démarrer

Vérifier la lecture de la configuration par le compte de service et l'unité
avant activation. La commande `check` contrôle la structure du fichier.
Elle ne vérifie ni les SN sur le réseau ni la connexion MQTT.

En cas d'erreur de syntaxe TOML, `check` indique le fichier, la ligne,
la colonne et le motif sans reproduire la ligne privée. Dans
`[domoticz.idx]`, chaque clé active exige un entier positif unique.
Si un IDX manque encore, commenter la ligne entière avec `#`.
Une ligne telle que `"interne.soc_bms" =` est invalide, même en simulation.

```sh
sudo -u zenmonitor /opt/zenmonitor/bin/zenmonitor -c /etc/zenmonitor/config.toml check
sudo systemd-analyze verify /etc/systemd/system/zenmonitor.service
sudo systemctl daemon-reload
sudo systemctl enable --now zenmonitor.service
sudo systemctl status zenmonitor.service
sudo journalctl -u zenmonitor.service -n 50 --no-pager
sudo -u zenmonitor /opt/zenmonitor/bin/zenmonitor -c /etc/zenmonitor/config.toml status
```

Vérifier dans le journal la souscription à `Zendure/#` et la reprise de
chaque pack. Les diagnostics de `status` correspondent au dernier instantané,
actualisé par défaut toutes les 60 secondes.

## Mise à jour

La [référence des paramètres](PARAMETRES.md) indique les valeurs par
défaut et les clés disponibles, y compris les mesures facultatives absentes
de `config.example.toml`.

La configuration existante reste utilisable. Pour ajouter les mesures,
fusionner les clés voulues de `[domoticz.idx]` dans la section existante
du fichier privé. Conserver les anciens IDX et les paramètres des packs.
Les IDX 90001 à 90030 sont réservés aux essais en simulation.
Sur une installation existante, activer `voltage = "totalVol"` et
`voltage_scale = 1.0` dans `[fields]` pour lire les tensions MQTT en volts.
Pour obtenir une puissance négative en décharge, remplacer le suffixe
`.reported_W` par `.power_W` dans les trois clés de `[domoticz.idx]`
en conservant les numéros des IDX. Les anciennes valeurs déjà historisées
restent non signées.
Pour les [températures des batteries](UTILISATION.md#températures-des-batteries),
configurer `temperature` et `temperature_offset` ensemble et associer les
trois clés `temperature_C` aux IDX des capteurs de température Domoticz.
Dans `[domoticz]`, `enabled = true` active tous les IDX renseignés.
Un changement de configuration seul nécessite de vérifier le fichier avec
`check`, puis de redémarrer le service. L'exécutable qui signale déjà
`MQTT totalVol observé` prend en charge ce réglage.
Vérifier la [disponibilité des mesures sur MQTT](UTILISATION.md#comparaison-des-soc-et-transition-depuis-http)
avant de retirer une lecture HTTP externe ou de réutiliser son IDX.

La nouvelle version reprend les anciens instantanés. Les compteurs de durée
et d'interruptions commencent à la mise à jour, sans reconstituer la nuit
précédente. Les Ah, Wh et EFC sont conservés. Le redémarrage applique la
règle habituelle de reprise du SoC par SN. Pour revenir à l'ancien exécutable,
garder une copie de l'état antérieur, car il ne connaît pas les nouveaux champs.

Préparer le nouvel exécutable comme ci-dessus. Arrêter proprement le service
pour enregistrer les compteurs. Conserver la configuration et tout le contenu
de `/var/lib/zenmonitor`. Sauvegarder ces deux répertoires avant la mise à jour.

```sh
sudo systemctl stop zenmonitor.service
sudo install -o root -g root -m 0755 dist/zenmonitor /opt/zenmonitor/bin/zenmonitor
sudo install -o root -g root -m 0644 systemd/zenmonitor.service /etc/systemd/system/zenmonitor.service
sudo systemctl daemon-reload
sudo -u zenmonitor /opt/zenmonitor/bin/zenmonitor -c /etc/zenmonitor/config.toml check
sudo systemctl start zenmonitor.service
sudo journalctl -u zenmonitor.service -n 30 --no-pager
```
