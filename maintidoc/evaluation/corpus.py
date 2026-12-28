"""Corpus de maintenance FICTIF pour entraîner et évaluer le reranker.

- 30 équipements (10 familles x 3 modèles), 16 passages chacun, comme dans un manuel.
- Découpage PAR ÉQUIPEMENT : les équipements de test n'apparaissent jamais dans les
  questions d'entraînement.
- Entraînement, validation et test ont chacun leurs propres formulations : on choisit l'époque
  et on mesure la généralisation, pas la mémorisation des gabarits.
"""
from __future__ import annotations

import json
import random
from dataclasses import asdict, dataclass
from pathlib import Path

# famille -> (préfixe, article + nom, organe tournant, organe à surveiller, consommable, fluide, 4 pannes)
# panne = (libellé technique, cause, remède, plainte du technicien)
FAMILLES = {
    "pompe centrifuge": ("PC", "la pompe", "la roue", "la garniture mécanique", "la garniture", "eau de procédé", [
        ("Cavitation détectée", "pression d'aspiration trop faible ou crépine colmatée", "nettoyer la crépine et vérifier l'ouverture de la vanne d'aspiration", "un bruit de graviers à l'intérieur"),
        ("Débit insuffisant", "roue usée ou poche d'air dans le corps", "purger l'air puis mesurer le jeu de la roue", "ça ne refoule presque plus rien"),
        ("Fuite à l'étanchéité", "faces de la garniture rayées", "remplacer la garniture mécanique et contrôler l'arbre", "de l'eau coule le long de l'arbre"),
        ("Désamorçage", "clapet de pied non étanche", "réamorcer puis remplacer le clapet de pied", "elle tourne à vide dès le démarrage")]),
    "compresseur à vis": ("CV", "le compresseur", "le bloc à vis", "le séparateur d'huile", "le filtre séparateur", "air comprimé", [
        ("Température de refoulement élevée", "radiateur encrassé ou niveau d'huile bas", "souffler le radiateur et compléter l'huile", "l'air qui sort est brûlant"),
        ("Pression réseau non atteinte", "fuite sur le réseau ou vanne d'admission bloquée", "rechercher les fuites puis débloquer la vanne d'admission", "ça tourne sans arrêt et le manomètre ne monte pas"),
        ("Entraînement d'huile", "filtre séparateur saturé", "remplacer le filtre séparateur", "on retrouve de l'huile dans les tuyaux d'air"),
        ("Défaut soupape de sûreté", "soupape tarée trop bas ou encrassée", "faire contrôler la soupape par une personne habilitée", "la soupape crache régulièrement")]),
    "moteur asynchrone": ("MA", "le moteur", "le rotor", "les enroulements", "les roulements", "air ambiant", [
        ("Surintensité", "surcharge mécanique ou phase manquante", "mesurer les trois courants et vérifier la charge entraînée", "le disjoncteur saute au bout de quelques minutes"),
        ("Défaut d'isolement", "humidité dans les bobinages", "mesurer l'isolement puis étuver le stator", "le différentiel déclenche par temps humide"),
        ("Échauffement stator", "ventilation obstruée", "nettoyer le capot et les ailettes de refroidissement", "on ne peut plus poser la main sur la carcasse"),
        ("Blocage rotor", "roulement grippé", "consigner puis remplacer les roulements", "ça grogne mais l'arbre ne bouge pas")]),
    "convoyeur à bande": ("CB", "le convoyeur", "le tambour moteur", "la bande", "les racleurs", "produit en vrac", [
        ("Déport de bande", "rouleaux encrassés ou tambour mal aligné", "nettoyer les rouleaux puis régler l'alignement du tambour", "le tapis part toujours du même côté"),
        ("Patinage", "tension de bande insuffisante", "retendre la bande selon la valeur du tableau", "le tambour tourne mais le tapis n'avance pas"),
        ("Arrêt d'urgence à câble actionné", "câble tiré ou interrupteur défectueux", "contrôler le câble puis réarmer l'interrupteur", "la ligne refuse de repartir après qu'on a tiré la corde"),
        ("Bourrage goulotte", "produit humide aggloméré", "consigner et dégager la goulotte", "la matière s'entasse à la jetée")]),
    "ventilateur industriel": ("VI", "le ventilateur", "la turbine", "les paliers", "les courroies", "air de procédé", [
        ("Balourd turbine", "dépôt de poussière sur les pales", "nettoyer les pales puis rééquilibrer", "tout le châssis tremble"),
        ("Courroie rompue", "usure ou mauvais alignement des poulies", "remplacer le jeu complet de courroies et aligner les poulies", "le moteur tourne mais il n'y a plus de souffle"),
        ("Débit d'air faible", "filtre amont colmaté", "remplacer le filtre et contrôler les registres", "l'aspiration ne tire plus"),
        ("Palier bruyant", "graissage insuffisant", "regraisser puis suivre la vibration", "un sifflement continu côté poulie")]),
    "presse hydraulique": ("PH", "la presse", "le vérin", "le groupe hydraulique", "les joints de vérin", "huile hydraulique", [
        ("Chute de pression", "fuite interne au vérin ou limiteur déréglé", "tester le vérin puis vérifier le limiteur", "elle n'a plus de force"),
        ("Huile trop chaude", "échangeur encrassé", "nettoyer l'échangeur et vérifier le circuit d'eau", "l'huile fume dans le bac"),
        ("Filtre colmaté", "huile polluée", "remplacer le filtre et analyser l'huile", "le voyant du filtre est passé au rouge"),
        ("Défaut barrière immatérielle", "optique sale ou désalignée", "nettoyer les optiques et réaligner les cellules", "le coulisseau ne descend plus alors que rien ne gêne")]),
    "échangeur à plaques": ("EP", "l'échangeur", "le circulateur", "les plaques", "les joints de plaques", "eau glycolée", [
        ("Encrassement des plaques", "dépôt de tartre", "effectuer un nettoyage chimique en place", "l'eau ressort à peine tiède"),
        ("Mélange des circuits", "plaque percée", "réaliser une épreuve à la fluorescéine et remplacer la plaque", "du glycol apparaît côté eau propre"),
        ("Fuite externe", "joints vieillis ou serrage insuffisant", "contrôler la cote de serrage puis changer les joints", "une flaque se forme sous le bâti"),
        ("Perte de charge élevée", "filtre amont bouché", "nettoyer le filtre amont", "l'écart entre les deux manomètres augmente")]),
    "réducteur à engrenages": ("RE", "le réducteur", "le pignon d'attaque", "la denture", "les joints à lèvres", "huile d'engrenage", [
        ("Usure de denture", "lubrification insuffisante", "contrôler la portée des dents et analyser l'huile", "un claquement à chaque tour"),
        ("Niveau d'huile bas", "joint à lèvre usé", "compléter l'huile puis remplacer le joint", "des traces grasses sous le carter"),
        ("Échauffement carter", "excès d'huile ou reniflard bouché", "ajuster le niveau et nettoyer le reniflard", "la peinture du carter cloque"),
        ("Désalignement accouplement", "fixations desserrées", "resserrer puis réaligner au comparateur", "l'accouplement s'effrite")]),
    "vanne motorisée": ("VM", "la vanne", "la tige", "le servomoteur", "le presse-étoupe", "vapeur basse pression", [
        ("Course incomplète", "fins de course déréglés", "refaire l'apprentissage des fins de course", "elle reste entrouverte"),
        ("Couple excessif", "tige grippée", "nettoyer et graisser la tige", "l'actionneur force puis abandonne"),
        ("Perte de signal 4-20 mA", "câble coupé ou carte défaillante", "mesurer la boucle de courant et contrôler les bornes", "la supervision n'affiche plus sa position"),
        ("Fuite presse-étoupe", "garniture tassée", "resserrer le fouloir puis changer la tresse", "un jet de vapeur sort autour de la tige")]),
    "groupe électrogène": ("GE", "le groupe", "le vilebrequin", "l'alternateur", "le filtre à gazole", "gazole", [
        ("Échec démarrage", "batterie déchargée ou air dans le gazole", "tester la batterie puis purger le circuit", "il lance mais ne prend pas"),
        ("Pression d'huile basse", "niveau bas ou pompe usée", "arrêter immédiatement et contrôler le niveau", "le témoin en forme de burette s'allume"),
        ("Fréquence instable", "régulateur de vitesse déréglé", "contrôler le régulateur et le filtre à gazole", "les lampes clignotent quand il alimente l'atelier"),
        ("Surchauffe liquide", "radiateur obstrué", "nettoyer le radiateur et vérifier la courroie", "l'aiguille du liquide est dans la zone rouge")]),
}

# thème -> formulations (entraînement, validation, test). {e} = « la pompe PC-210 », {E} = « PC-210 »
# Les trois jeux de formulations sont disjoints.
QUESTIONS = {
    "specs": ([
        "Quelle est la puissance nominale de {E} ?", "Donne les caractéristiques techniques de {e}", "vitesse de rotation {E}",
        "Sous quelle tension fonctionne {e} ?", "Combien pèse {E} ?", "À quel régime tourne {e} ?", "plaque signalétique {E}",
        "Quelle puissance prévoir au départ électrique pour {e} ?", "{E} : données constructeur"],
        ["Combien de kW consomme {e} ?", "fiche technique {E} : masse et tension d'alimentation"],
        ["Je dois choisir un palan pour lever {e}, quel est son poids ?", "nombre de tours par minute {E}"]),
    "consignation": ([
        "Comment consigner {e} avant intervention ?", "Procédure de consignation {E}", "Quelles étapes de verrouillage pour {e} ?",
        "Comment isoler {e} des énergies ?", "Quelles précautions avant d'ouvrir {e} ?", "condamnation électrique {E}",
        "Comment être sûr qu'il n'y a plus de courant sur {e} ?", "Qui a le droit d'intervenir sur {E} ?", "{E} : purge des énergies avant travaux"],
        ["Que faire pour travailler sans danger sur {e} ?", "mise en sécurité et cadenassage {E}"],
        ["Je vais mettre les mains dans {e}, par quoi je commence pour ne pas me blesser ?", "pose du cadenas {E}"]),
    "demarrage": ([
        "Comment démarrer {e} ?", "Procédure de mise en service de {E}", "Que contrôler avant de lancer {e} ?",
        "Première mise en route de {E}", "Comment vérifier le sens de rotation de {e} ?", "essai à vide {E}",
        "{e} vient d'être installé(e), comment le ou la lancer ?", "Comment monter en charge {e} ?", "étapes de redémarrage {E}"],
        ["Dans quel ordre remettre {e} en route après un arrêt ?", "remise en marche {E}"],
        ["La maintenance est finie, comment je relance {e} ?", "contrôles au lancement {E}"]),
    "arret": ([
        "Comment arrêter {e} ?", "Procédure d'arrêt normal {E}", "Que faire à l'arrêt prolongé de {e} ?",
        "Comment stocker {e} plusieurs semaines ?", "Faut-il vidanger {e} avant une longue inactivité ?", "mise à l'arrêt {E}",
        "Comment protéger {e} de la rouille quand on ne l'utilise pas ?", "hivernage {E}", "Comment couper {e} proprement ?"],
        ["{e} ne va pas servir pendant deux mois, quelles précautions ?", "mise hors service {E}"],
        ["L'usine ferme en août, que prévoir pour {e} ?", "conservation de {E} à l'arrêt"]),
    "lubrification": ([
        "Quel lubrifiant utiliser pour {e} ?", "Fréquence de graissage {E}", "Quantité de graisse pour {e}",
        "Avec quoi graisser {e} ?", "Combien de grammes faut-il injecter dans les paliers de {E} ?", "intervalle de lubrification {E}",
        "Peut-on mélanger deux graisses sur {e} ?", "périodicité de l'appoint de graisse {E}", "Quand regraisser les roulements de {e} ?"],
        ["Tous les combien d'heures faut-il graisser {e} ?", "référence de graisse {E}"],
        ["Je n'ai plus que de la graisse standard au magasin, laquelle est prévue pour {e} ?", "dose de graisse {E}"]),
    "vibration": ([
        "Quel est le seuil de vibration de {E} ?", "Limite d'alarme vibratoire pour {e}", "Vibrations admissibles {E}",
        "{e} vibre beaucoup, est-ce normal ?", "Que faire si les vibrations de {e} augmentent ?", "mesure vibratoire {E}",
        "À quelle valeur vibratoire faut-il couper {e} ?", "Quand demander une analyse spectrale sur {e} ?", "niveau vibratoire maximal {E}"],
        ["À partir de combien de mm/s faut-il stopper {e} ?", "{e} tremble, quelle valeur est acceptable ?"],
        ["J'ai relevé 4 mm/s sur {e}, je laisse tourner ?", "secousses anormales {E}, limite"]),
    "temperature": ([
        "Quelle température maximale pour {e} ?", "Seuil d'alarme température {E}", "Température normale des paliers de {E}",
        "{e} chauffe, à partir de quand s'inquiéter ?", "Comment mesurer la température de {e} ?", "déclenchement thermique {E}",
        "Les paliers de {e} sont brûlants, quelle est la limite ?", "température de fonctionnement {E}", "surveillance de l'échauffement des paliers {E}"],
        ["{e} me paraît chaud, jusqu'à combien de degrés est-ce normal ?", "échauffement toléré {E}"],
        ["Le pistolet infrarouge affiche 80 °C sur {e}, c'est grave ?", "paliers trop chauds {E}, limite"]),
    "couple": ([
        "Quel couple de serrage pour {e} ?", "Couple des boulons de fixation {E}", "Valeur de serrage des vis de {E}",
        "Comment serrer les boulons du châssis de {e} ?", "Quand resserrer les fixations de {e} ?", "serrage en croix {E}",
        "Quelle classe de boulons sur {e} ?", "newton-mètre fixation {E}", "Les boulons de {e} se desserrent, quel serrage appliquer ?"],
        ["À combien de N·m régler la clé dynamométrique sur {e} ?", "visserie du châssis {E}, ordre et valeur"],
        ["Je remonte {e} sur son socle, je serre à combien ?", "effort de serrage ancrages {E}"]),
    "preventif": ([
        "Quel est le plan de maintenance préventive de {E} ?", "Opérations mensuelles sur {e}", "Que vérifier chaque semaine sur {e} ?",
        "Programme d'entretien annuel {E}", "Quelles sont les visites systématiques de {e} ?", "ronde hebdomadaire {E}",
        "Que contrôler une fois par an sur {e} ?", "calendrier de maintenance {E}", "Quand ouvrir {e} pour mesurer les jeux ?"],
        ["Quels contrôles réguliers planifier pour {e} ?", "gamme d'entretien périodique {E}"],
        ["Je prépare le planning de l'équipe, que faut-il prévoir pour {e} ?", "check-list d'inspection {E}"]),
    "pieces": ([
        "Quelles pièces de rechange pour {e} ?", "Référence des roulements de {E}", "Liste des pièces d'usure {E}",
        "Quel roulement est monté sur {e} ?", "Quelle est la référence du jeu de joints de {E} ?", "références magasin {E}",
        "Combien de pièces garder en stock pour {e} ?", "nomenclature {E}", "Je cherche le numéro de pièce du kit de {e}"],
        ["Que faut-il garder en magasin pour {e} ?", "code article à commander pour {E}"],
        ["Je passe une commande au fournisseur pour {e}, quels numéros indiquer ?", "consommables à approvisionner {E}"]),
    "remplacement": ([
        "Comment remplacer {c} de {E} ?", "Procédure de changement : {c}, {E}", "Démontage : {c} sur {e}",
        "Comment monter un élément neuf ({c}) sur {e} ?", "Quel essai faire après avoir changé {c} de {E} ?", "échange {c} {E}",
        "Dans quel ordre démonter {e} pour accéder à {c} ?", "remontage {c} {E}", "Comment extraire {c} de {e} sans abîmer les portées ?"],
        ["Étapes pour mettre à neuf {c} sur {E}", "{c} de {E} HS, comment les ou la changer ?"],
        ["J'ai reçu la pièce neuve ({c}) pour {e}, comment je la pose ?", "mode opératoire de substitution : {c}, {E}"]),
    "environnement": ([
        "Dans quelles conditions installer {e} ?", "Température ambiante admissible {E}", "Indice de protection de {E}",
        "Quel espace laisser autour de {e} ?", "Quelle humidité maximale pour {e} ?", "implantation {E}",
        "{e} peut-il ou peut-elle rester sous la pluie ?", "dégagement nécessaire {E}", "Faut-il un abri pour {e} ?"],
        ["Peut-on placer {e} dehors ou dans un local poussiéreux ?", "exigences du local pour {E}"],
        ["On veut déplacer {e} contre un mur du hangar, c'est possible ?", "conditions d'ambiance {E}"]),
    "alarme": ([
        "Que signifie l'alarme {k} sur {E} ?", "{e} affiche {k}, que faire ?", "Cause du défaut « {d} » sur {E}",
        "{E} en défaut {k}", "Comment acquitter {k} sur {e} ?", "Sur {e} : {p1}. Que vérifier ?", "{E} : {p1}",
        "Problème sur {e}, {p1}", "Pourquoi {p1} sur {E} ?"],
        ["Sur {E}, {p} : d'où ça vient ?", "Le pupitre de {e} indique {k}, quelle est l'action corrective ?"],
        ["Au secours, {p2} sur {e}, je fais quoi ?", "code {k} {E} signification et remède"]),
}

# plaintes par famille, dans l'ordre des 4 pannes : (entraînement, test). La validation utilise celles de FAMILLES.
PLAINTES = {
    "pompe centrifuge": (["elle claque comme si des billes roulaient dedans", "la cuve se remplit beaucoup trop lentement", "ça goutte sous l'arbre", "elle perd son eau quand on l'arrête"],
                         ["ça crépite à l'aspiration", "on n'a plus qu'un filet en sortie", "le sol est mouillé près du joint d'arbre", "rien ne monte quand je la mets en marche"]),
    "compresseur à vis": (["il se met en sécurité parce qu'il est trop chaud", "les outils pneumatiques manquent de force", "il faut rajouter de l'huile toutes les semaines", "la valve de sécurité s'ouvre toute seule"],
                          ["la sortie d'air est bouillante", "on n'atteint jamais les 7 bars", "l'air comprimé laisse des taches grasses", "ça siffle fort par la soupape"]),
    "moteur asynchrone": (["le relais thermique déclenche souvent", "on prend une châtaigne en touchant la carcasse", "ça sent le vernis chaud", "il ronfle sans tourner"],
                          ["il tire trop d'ampères", "la protection différentielle tombe après le lavage", "le corps du moteur est bouillant", "impossible de faire tourner l'arbre à la main"]),
    "convoyeur à bande": (["la bande frotte sur le bâti", "la bande glisse quand elle est chargée", "tout est arrêté depuis que quelqu'un a touché au câble", "le produit déborde en sortie"],
                          ["la bande se décale vers la gauche", "ça ripe et ça sent le caoutchouc", "le câble de sécurité a été tiré et rien ne redémarre", "la chute est complètement bouchée"]),
    "ventilateur industriel": (["il secoue tout le plancher", "on entend un claquement puis plus d'air", "la hotte n'aspire presque plus", "ça grince côté transmission"],
                               ["les boulons du socle se desserrent tellement ça bouge", "la poulie tourne dans le vide", "la poussière reste dans l'atelier", "un bruit aigu vient du roulement"]),
    "presse hydraulique": (["elle n'arrive plus à emboutir", "le groupe monte trop en température", "l'indicateur de colmatage est allumé", "elle refuse le cycle alors que la zone est libre"],
                           ["le vérin n'appuie plus assez", "le réservoir est brûlant", "l'alerte filtration s'affiche", "la sécurité optique bloque la descente"]),
    "échangeur à plaques": (["on ne récupère plus assez de chaleur", "l'eau propre a un goût sucré", "ça suinte entre les plaques", "la pression chute à travers l'appareil"],
                            ["le chauffage ne monte plus en température", "les deux fluides se mélangent", "ça goutte par terre à côté du bâti", "le débit baisse et la pompe force"]),
    "réducteur à engrenages": (["ça cogne régulièrement à l'intérieur", "il laisse des gouttes d'huile au sol", "le carter est brûlant", "l'accouplement fait de la poussière de caoutchouc"],
                               ["on trouve de la limaille dans l'huile", "la jauge est au minimum", "on se brûle en touchant le boîtier", "les deux arbres ne sont plus en face"]),
    "vanne motorisée": (["elle ne ferme pas jusqu'au bout", "le moteur se met en protection pendant la manœuvre", "l'écran indique une position fausse", "de la vapeur s'échappe en haut"],
                        ["ça passe encore alors qu'elle est commandée fermée", "elle se bloque à mi-chemin", "plus de retour d'information en salle de contrôle", "ça fuit autour de l'axe"]),
    "groupe électrogène": (["il tousse et s'arrête aussitôt", "le voyant d'huile reste allumé", "la tension fait varier l'éclairage", "le liquide de refroidissement bout"],
                           ["rien ne se passe quand je tourne la clé", "l'alerte lubrification est apparue en marche", "les moteurs de l'atelier changent de vitesse tout seuls", "de la vapeur sort du radiateur"]),
}


@dataclass
class Passage:
    id: str
    equipement: str
    famille: str
    theme: str
    titre: str
    texte: str

    @property
    def contenu(self) -> str:
        return f"{self.titre}\n{self.texte}"


def _contracter(t: str) -> str:
    """« de le » -> « du », etc."""
    for a, b in ((" de le ", " du "), (" de les ", " des "), (" à le ", " au "), (" à les ", " aux ")):
        t = t.replace(a, b)
    return t


def _passages(famille: str, code: str, rng: random.Random) -> tuple[list[Passage], dict[str, dict]]:
    _, nom, tournant, organe, conso, fluide, pannes = FAMILLES[famille]
    kw, tr = rng.choice([4, 7.5, 11, 18.5, 30, 45, 75]), rng.choice([735, 980, 1450, 2950])
    vib = rng.choice([2.8, 3.5, 4.5, 5.6]); vib_stop = round(vib * rng.choice([1.6, 1.8, 2.0]), 1)
    temp = rng.choice([65, 70, 75, 80]); couple = rng.choice([45, 60, 85, 110, 145]); heures = rng.choice([500, 1000, 1500, 2000])
    graisse = rng.choice(["LGMT 3", "Multis EP 2", "Alvania R3", "Mobilith SHC 100"]); g = rng.randint(8, 40)
    roul = rng.choice(["6308-2Z", "6310-C3", "22212-E", "NU 312"]); ip = rng.choice(["IP54", "IP55", "IP65"])
    amb = rng.choice([40, 45, 50])
    infos: dict[str, dict] = {}
    out: list[Passage] = []

    def add(theme: str, titre: str, texte: str, suffixe: str = "", **extra):
        pid = f"{code}#{theme}{suffixe}"
        out.append(Passage(pid, code, famille, theme, f"{famille.capitalize()} {code} — {titre}", _contracter(texte)))
        infos[pid] = {"c": conso, **extra}

    add("specs", "Données générales", f"Puissance {kw} kW ; {tr} tr/min ; alimentation 400 V triphasé 50 Hz ; masse {rng.randint(80, 1900)} kg ; fluide ou produit : {fluide}.")
    add("consignation", "Sécurité avant intervention", f"Couper le sectionneur général, poser le cadenas personnel et l'étiquette, puis dissiper les énergies résiduelles ({fluide}, pression, ressorts). Vérifier l'absence de tension avec un VAT avant d'ouvrir les capots. Seul le personnel habilité peut intervenir.")
    add("demarrage", "Mise en service", f"Contrôler le serrage des fixations, le sens de rotation et la libre rotation de {tournant}. Ouvrir progressivement les organes d'isolement, lancer à vide cinq minutes, puis monter en charge en surveillant l'intensité absorbée.")
    add("arret", "Arrêt et stockage", f"Réduire la charge, couper la commande et attendre l'immobilisation complète. Au-delà de trois semaines d'inactivité, vidanger, protéger {organe} contre la corrosion et tourner l'arbre d'un quart de tour chaque semaine.")
    add("lubrification", "Lubrification", f"Roulements : {g} g de {graisse} toutes les {heures} heures de fonctionnement. Ne pas mélanger des graisses à savons différents. Purger l'ancienne graisse avant l'appoint.")
    add("vibration", "Surveillance vibratoire", f"Vitesse efficace mesurée sur palier : alarme à {vib} mm/s, arrêt obligatoire à {vib_stop} mm/s (bande 10-1000 Hz). Une hausse de plus de 25 % entre deux relevés impose une analyse spectrale.")
    add("temperature", "Surveillance thermique", f"En régime établi, les paliers restent sous {temp} °C. Alarme à {temp + 10} °C, déclenchement à {temp + 20} °C. Mesurer au thermomètre infrarouge après trente minutes de marche.")
    add("couple", "Assemblage", f"Boulons de fixation du châssis M16 classe 8.8 : {couple} N·m, serrage en croix en deux passes. Resserrer après 50 heures de fonctionnement.")
    add("preventif", "Plan d'entretien", f"Hebdomadaire : contrôle visuel et niveau sonore. Mensuel : état de {organe}, propreté, relevé d'intensité. Annuel : ouverture, mesure des jeux et remplacement des éléments d'usure.")
    add("pieces", "Nomenclature d'usure", f"Roulement {roul} (x2), référence magasin {code}-R{rng.randint(100, 999)} ; lot de rechange ({conso}) : {code}-K{rng.randint(100, 999)} ; jeu de joints : {code}-J{rng.randint(100, 999)}. Stock minimal conseillé : un kit complet.")
    add("remplacement", f"Échange standard : {conso}", f"Consigner la machine, déposer le capot, repérer la position des pièces puis extraire l'ensemble usé avec l'outillage adapté. Nettoyer les portées, monter l'élément neuf sans choc, contrôler le jeu et faire un essai à vide de dix minutes.")
    add("environnement", "Implantation", f"Température ambiante de 5 à {amb} °C, humidité inférieure à 85 % sans condensation. Protection {ip}. Laisser 80 cm de dégagement ; prévoir un abri en cas d'installation extérieure.")
    base = rng.randint(1, 5) * 10
    for i, (defaut, cause, remede, plainte) in enumerate(pannes, 1):
        k = f"E{base + i:02d}"
        add("alarme", f"Code {k} : {defaut}", f"Cause probable : {cause}. Action : {remede}. Acquitter le défaut {k} une fois la cause supprimée.", f"_{k}", k=k, d=defaut.lower(), p=plainte,
            p1=PLAINTES[famille][0][i - 1], p2=PLAINTES[famille][1][i - 1])
    return out, infos


def construire(graine: int = 42) -> dict:
    """Retourne {"passages": [...], "train"/"val"/"test": [{"question", "pertinents"}]}."""
    rng = random.Random(graine)
    passages: list[Passage] = []
    jeux: dict[str, list[dict]] = {"train": [], "val": [], "test": []}
    for f, famille in enumerate(FAMILLES):
        prefixe, nom = FAMILLES[famille][:2]
        for m, num in enumerate(rng.sample(range(11, 99), 3)):
            code = f"{prefixe}-{num}0"
            ps, infos = _passages(famille, code, rng)
            passages += ps
            # 18 équipements en entraînement, 4 en validation, 8 en test
            jeu = "test" if m == 2 and f % 5 < 4 else "val" if m == 1 and f % 3 == 0 else "train"
            for p in ps:
                gabarits = QUESTIONS[p.theme][("train", "val", "test").index(jeu)]
                for g in gabarits:
                    q = _contracter(g.format(e=f"{nom} {code}", E=code, **infos[p.id]))
                    jeux[jeu].append({"question": q, "pertinents": [p.id], "theme": p.theme})
    for lignes in jeux.values():
        rng.shuffle(lignes)
    return {"passages": passages, **jeux}


def ecrire(dossier: str | Path, graine: int = 42) -> dict[str, int]:
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    data = construire(graine)
    data["passages"] = [asdict(p) for p in data["passages"]]
    for nom, lignes in data.items():
        with open(dossier / f"{nom}.jsonl", "w", encoding="utf-8") as f:
            f.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in lignes)
    return {k: len(v) for k, v in data.items()}


def lire(dossier: str | Path) -> dict:
    out = {}
    for nom in ("passages", "train", "val", "test"):
        with open(Path(dossier) / f"{nom}.jsonl", encoding="utf-8") as f:
            out[nom] = [json.loads(l) for l in f if l.strip()]
    out["passages"] = [Passage(**p) for p in out["passages"]]
    return out
