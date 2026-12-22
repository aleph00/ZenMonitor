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

Depuis la racine des sources, avec un compte ordinaire, construire et
vérifier l'archive Python exécutable. Ces commandes restent hors réseau.

```sh
/usr/bin/python3 -m unittest -v
/usr/bin/python3 build.py
./dist/zenmonitor -c config.example.toml check
```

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
