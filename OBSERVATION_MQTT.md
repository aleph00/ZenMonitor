# ZenMonitor — observation MQTT du 22 décembre 2026

**Le courant par pack est directement exploitable en ampères signés.**
Les trois identifiants de pack vus sur MQTT correspondent aux trois SN du
rapport local du SolarFlow. La puissance de chaque pack reste positive
pendant la décharge observée. Son signe ne permet donc pas de déduire
le sens du courant.

## Méthode

Deux souscriptions temporaires à `Zendure/#` avec `mosquitto_sub` en QoS 0,
sans publication. Les heures sont celles de réception sur la machine
d'observation, en heure de Paris. Les fenêtres sont disjointes. Aucun
intervalle entre les deux n'entre dans les statistiques.

| Début | Durée d'écoute | Messages reçus | Dont retenus | Topics distincts |
|---|---:|---:|---:|---:|
| 21 h 14 min 25 s | 120 s | 219 | 1 | 16 |
| 21 h 22 min 28 s | 240 s | 378 | 1 | 15 |
| Ensemble | 360 s | 597 | 2 | 17 |

Un seul GET local de `/properties/report` à 21 h 15 min 25 s a servi
au contrôle des unités. Les rapprochements se font par égalité exacte
des SN. Les lettres A, B et C sont des alias propres à ce rapport.
Les adresses, les SN et les captures brutes restent hors du dépôt.

## Contrôle des unités par pack

Les derniers messages de courant et de puissance précèdent le GET de
1,33 à 1,36 s. Pour les trois packs, les six valeurs concordent après
décodage du courant brut. Les colonnes `packType`, SoC et tension
proviennent du GET.

| Pack | `packType` | SoC brut | `batcur` brut | `batcur` MQTT (A) | `power` brut et MQTT (W) | `totalVol` brut |
|---|---:|---:|---:|---:|---:|---:|
| A | 350 | 27 % | 65502 | −3,4 | 165 | 4860 |
| B | 350 | 27 % | 65501 | −3,5 | 170 | 4860 |
| C | 500 | 26 % | 65526 | −1,0 | 48 | 4860 |

Le rapport indique `state = 2` pour chaque pack, `packState = 2`,
`packNum = 3`, `electricLevel = 26` et `socStatus = 0`.
Pour A, le calcul sur le **JSON brut** donne
`(65502 − 65536) / 10 = −3,4 A`. Le contenu MQTT est déjà `-3.4`.
À 48,60 V selon le rapport, la puissance DC calculée vaut environ
−165,2 W. Le message MQTT `power` vaut `165`. Ce contrôle ponctuel
ne justifie pas d'utiliser une tension fixe pour les Wh.

Les tensions de cellule brutes valaient 324 pour les trois packs.
Les valeurs MQTT de l'ordre de `3.24` sont cohérentes avec des volts
déjà convertis. Les deux sources ne sont pas synchrones. Pour le pack A,
le minimum est passé de `3.23` à `3.24` entre les messages entourant le GET.

## Structure des topics

Le broker livre des propriétés séparées, avec une valeur scalaire par
message. Les segments entre chevrons sont à remplacer localement.

| Chemin observé | Interprétation |
|---|---|
| `Zendure/sensor/<SN_pack>/<SN_pack>_<champ>` | Le même SN figure deux fois. Vérifier la concordance et l'appartenance aux packs configurés. |
| `Zendure/sensor/<SN_appareil>/<champ>` | Données globales du SolarFlow. |
| `Zendure/<SN_appareil>/availability` | Message retenu `online` à chaque connexion. Il ne date aucune mesure. |
| `Zendure/number/<SN_appareil>/outputLimit` | Valeur observée en lecture seule, sans usage pour l'intégration. |

### Champs et unités

| Portée | Champ MQTT | Lecture des valeurs observées |
|---|---|---|
| Pack | `batcur` | Ampères signés. Décharge négative vérifiée sur les trois packs. |
| Pack | `power` | Watts positifs en décharge. Garder le courant comme référence pour le signe. |
| Pack | `minVol`, `maxVol` | Volts par cellule. Calculer `(maxVol − minVol) × 1000` en mV uniquement avec deux valeurs fraîches du même pack. |
| Pack | `maxTemp` | `292.1` sur B, compatible avec `2921` brut divisé par dix. Conversion probable selon la convention du README, `292.1 − 273.1 = 19 °C`. À confirmer sur mesures simultanées. |
| Appareil | `electricLevel` | SoC global en %, distinct des trois SoC individuels. |
| Appareil | `packInputPower`, `outputHomePower` | Puissances globales en W, insuffisantes pour ventiler les flux DC entre packs. |
| Appareil | `hyperTmp` | Exemple MQTT `304.1` pour `3041` brut. Température de l'appareil, distincte de `maxTemp`. |
| Appareil | `remainOutTime` | Durée restante annoncée. Unité non vérifiée. |

## Fraîcheur des données

| Pack | Messages `batcur` | Plage (A) | Intervalle médian | Intervalle maximal | Autres champs de pack vus en plus de `power` |
|---|---:|---:|---:|---:|---|
| A | 43 | −3,5 à −2,9 | 5,07 s | 20,15 s | `minVol` |
| B | 42 | −3,7 à −3,1 | 5,06 s | 40,31 s | `maxVol`, `maxTemp` |
| C | 43 | −1,3 à −0,5 | 5,07 s | 25,20 s | `minVol` |

Chacun des 128 messages de courant avait un unique message de puissance
du même pack à moins de 250 ms, avec un écart maximal observé de 65,1 ms.
Cette proximité ne garantit pas des mesures simultanées. Sur C, les
valeurs −0,5 A et 29 W donneraient 58 V par division. Ne pas reconstruire
la tension du pack à partir de ces couples.

Le pack B illustre le risque d'utiliser la cadence globale pour intégrer
le courant. Entre 21 h 22 min 53 s et 21 h 23 min 33 s, son courant
passe de −3,2 à −3,3 A. Pendant les 40,31 s séparant ces deux messages,
le broker a livré sept valeurs intermédiaires de `outputHomePower` et
deux de `maxVol` pour ce même pack. Le moment du changement de courant
reste inconnu. À l'inverse, le pack A a publié deux fois de suite
−3,4 A à 10,11 s d'intervalle pendant la première fenêtre.

Il faudra donc dater chaque champ de chaque pack séparément. La réception
d'une tension de cellule ou d'une puissance globale ne rafraîchit pas le
courant. Ces observations suffisent à exclure une période fixe de 5 s
pour tous les courants. Elles ne suffisent pas à déterminer un délai
`max_hold_seconds` fiable. Au-delà de la limite configurée, suspendre
l'intégration et signaler l'incertitude sans combler le trou a posteriori.

## Ce qui reste à observer

Seul `availability` a été remis comme message retenu. Aucun JSON complet
ni aucune mesure individuelle retenue n'ont été reçus. L'absence d'un
champ pendant ces deux fenêtres ne prouve pas qu'il n'est jamais publié.

- **Reprise du SoC.** Une seule publication globale `electricLevel` à
  26 %, aucune de `socLevel` individuel. Le GET montre pourtant deux
  packs à 27 %. Attendre un SoC frais par SN, même si cela retarde la
  reprise. Ne pas recopier le SoC global.
- **Énergie DC.** Aucun `totalVol` sur MQTT pendant les deux fenêtres du 22 décembre.
  Aucun pack n'a fourni les deux extrêmes de tension de cellule.
- **Charge et calibration.** Aucun courant positif, ni `state`,
  `packState`, `packNum` ou `socStatus` sur MQTT. Le GET indique une
  décharge hors calibration. Il ne valide pas les transitions MQTT.

La prochaine observation utile couvrira une variation naturelle du SoC,
puis une période de charge et, lorsqu'elle se produira, une calibration.
Conserver les indicateurs de rétention et les heures de réception.
Ne déclencher aucun changement depuis ZenMonitor.

## Complément du 23 décembre 2026 à 10 h 26 min 28 s

Le démon a reçu `48.20` sur le champ MQTT individuel `totalVol` du
pack interne. La valeur est déjà en volts. La configuration utilise
`voltage = "totalVol"` et `voltage_scale = 1.0` pour les trois packs.
Chaque tension reste attachée au SN qui l'a publiée. La réception sur
le pack interne ne valide ni la présence ni la cadence des deux autres.
La conversion en centièmes de volt concerne seulement le JSON brut.
