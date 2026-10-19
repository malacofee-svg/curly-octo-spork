# Gard Watch

Appli Android perso pour la montre Gard Pro Ultra 3 (protocole GloryFit Pro).
Version 0.1 : connexion BLE, notifications avec le nom de l'appli, alerte si la liaison tombe, journal de diagnostic.

## Compiler (sans rien installer) avec GitHub
1. Crée un compte sur https://github.com/signup puis un dépôt vide : https://github.com/new
2. Sur la page du dépôt : « uploading an existing file », glisse TOUT le contenu du dossier décompressé (dossier `.github` compris), puis « Commit changes ».
3. Onglet « Actions » → workflow « build » → attends la coche verte (environ 4 à 6 min).
4. Ouvre l'exécution → « Artifacts » → télécharge `GardWatch-apk` (zip contenant app-debug.apk).

## Compiler avec Android Studio
Ouvre le dossier avec https://developer.android.com/studio puis Build → Build APK(s).

## Utilisation
Ferme Gard Pro Fit, Gadgetbridge et nRF Connect (une seule appli à la fois sur la montre).
Ouvre Gard Watch → autorise le Bluetooth → « Connecter la montre » → « Accès aux notifications » (active Gard Watch) → « Notification de test ».
« Copier le journal » pour m'envoyer ce que la montre répond.
