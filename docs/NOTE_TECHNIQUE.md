# Note technique — Partie I : RAG multimodal agentique

## 1. Modèles retenus

| Rôle | Modèle | Raison du choix |
|------|--------|-----------------|
| Embeddings texte | `BAAI/bge-m3` (1024 d.) | Open source, multilingue (FR/EN), bon en recherche dense ; recommandé par la feuille de route |
| Embeddings image | `openai/clip-vit-base-patch32` (512 d.) | Espace commun texte-image → recherche d'une figure à partir d'une question |
| Description d'image | `qwen2.5vl:3b` (Ollama) | VLM à poids ouverts, léger, exécutable en local |
| Génération | `qwen2.5:7b` (Ollama) | LLM open source, supporte l'appel d'outils (nécessaire pour l'agent) |

## 2. Outils

| Couche | Outil | Usage |
|--------|-------|-------|
| Parsing | LlamaIndex `PyMuPDFReader`, PyMuPDF | Texte par page, tableaux (`find_tables` → Markdown), images raster |
| Découpage | LlamaIndex `SentenceSplitter` | 512 tokens, chevauchement 64 ; un tableau = un nœud |
| Stockage | PostgreSQL 16 + pgvector (index HNSW cosinus) | 2 tables : `data_text_chunks`, `data_image_clip` |
| Recherche | `MultimodalRetriever` | Texte (BGE-M3) + CLIP, fusion Reciprocal Rank Fusion (k = 60), filtres par document et par type |
| Orchestration | LangChain `create_agent` | L'agent choisit entre 4 outils, max ~4 appels, historique limité à 4 tours |
| Interface | Streamlit | Upload, indexation avec progression, chat, affichage des sources et des images |

### Métadonnées stockées par élément
`doc_id` (hash SHA-1 du fichier), `doc_name`, `page`, `element_type` (`text` / `table` / `image`),
`element_id` (ex. `table_p8_1`, `image_p3_1`), `image_path`, `table_title`.
Elles permettent des citations vérifiables (document, page, élément) et la ré-indexation
sans doublon (suppression par `doc_id` avant insertion).

### Traitement des images
1. Extraction des images raster (≥ 80 px) et de la légende « Figure N: … » de la page.
2. Embedding CLIP de l'image → table `data_image_clip`.
3. Description textuelle par Qwen2.5-VL (repli sur la légende si Ollama/VLM indisponible) →
   indexée avec BGE-M3 dans la table texte : la figure devient interrogeable comme un passage.
4. À la requête, la question est encodée par CLIP (texte) et comparée aux images ; la même
   figure trouvée par les deux voies voit son score RRF cumulé.

### Gestion des citations
Le contexte est numéroté `[S1]…[Sn]`. Après génération, `cited_indices()` ne conserve que les
citations qui correspondent à une source réellement récupérée ; l'interface marque les sources
citées (✅) et non citées.

## 3. Limites connues

- **Figures vectorielles** : seules les images raster sont extraites. Un schéma dessiné en vectoriel
  dans le PDF n'est pas capturé (amélioration : rendre la zone de la figure en image).
- **Tableaux complexes** : `find_tables` gère mal les cellules fusionnées ; le texte du tableau
  apparaît aussi dans le passage de la page (léger doublon).
- **PDF scannés** : pas d'OCR à ce stade (prévu : Tesseract/PaddleOCR).
- **CLIP** : entraîné surtout sur l'anglais et des photos ; peu précis sur des schémas techniques
  et des requêtes en français. Les descriptions VLM compensent en partie.
- **Le LLM local** peut omettre une citation ou mal choisir un outil ; les citations invalides sont
  filtrées mais la justesse de l'affirmation n'est pas vérifiée automatiquement.
- **Pas de contrôle d'accès par document** : tout compte valide lit tous les manuels indexés.

## 4. Questions de test

Réponses attendues tirées du document (à comparer aux réponses obtenues en démonstration) :

| Question | Outil attendu | Réponse attendue | Source |
|----------|---------------|------------------|--------|
| Combien de têtes d'attention utilise le modèle ? | `search_documents` | h = 8 têtes parallèles | p. 5 |
| Quel score BLEU obtient le Transformer en anglais→allemand ? | `search_tables` | 28.4 BLEU (WMT 2014) | p. 1, Table 2 p. 8 |
| Quel score BLEU en anglais→français et en combien de temps ? | `search_tables` | 41.0 BLEU après 3,5 jours sur 8 GPU | p. 1, Table 2 p. 8 |
| Décris l'architecture du Transformer. | `search_figures` | Encodeur/décodeur empilés (N = 6), attention multi-têtes, feed-forward, connexions résiduelles | Figure 1, p. 3 |
| Que montre la Figure 2 ? | `search_figures` | Scaled Dot-Product Attention (gauche) et Multi-Head Attention (droite) | Figure 2, p. 4 |
| Quelle est la complexité par couche de la self-attention ? | `search_tables` | O(n²·d) | Table 1, p. 6 |
| Quel taux de dropout pour le modèle de base ? | `search_documents` | P_drop = 0,1 | p. 7 |
| Combien de warmup steps ? | `search_documents` | 4000 | p. 7 |
| Quelle est la pression nominale de la pompe P-101 ? | — | « Je ne trouve pas cette information… » (hors corpus) | — |

## 5. Vérifications réalisées

- Extraction sur le PDF fourni : 11 pages, 3 tableaux (Tables 1-3), 3 images (Figures 1 et 2)
  avec leurs légendes.
- Tests automatisés (`pytest`, 4 tests) contre un PostgreSQL 16 + pgvector 0.8 réel, avec faux
  modèles : indexation (29 nœuds : 23 passages, 3 tableaux, 3 images), ré-indexation sans doublon,
  filtrage par type, recherche CLIP, RAG simple et boucle d'outils de l'agent.
- Les réponses des vrais modèles (BGE-M3, CLIP, Qwen) restent à valider sur une machine avec
  Ollama ; les réponses du tableau ci-dessus sont celles attendues, pas des résultats observés.

---

# Partie II — Photos et reranker

- **Photo** : vérifiée (JPEG, PNG, WEBP), réorientée, réduite à 1280 px et ré-encodée, ce qui supprime les
  métadonnées (dont le GPS). Qwen2.5-VL répond en JSON validé par Pydantic ; les codes lus sur la plaque
  enrichissent la requête envoyée au RAG. La réponse sépare ce qui est vu de ce que dit le manuel.
- **Reranker** : `mmarco-mMiniLMv2-L12-H384-v1` (multilingue) relit 20 candidats. Adaptateur LoRA
  (r = 16, `query` et `value`, tête de classement entraînée), perte softmax à 1 positif contre 7 négatifs difficiles.
- **Protocole** : 30 équipements fictifs, 480 passages. Découpage par équipement (18 / 4 / 8) et formulations propres
  à chaque jeu. L'époque et le poids du reranker (`alpha`) sont choisis sur la validation. Le corpus étant généré, les scores ne prédisent pas
  ceux de vrais manuels.

# Partie III — Workflow et MCP

- **Pourquoi `interrupt` ?** L'exécution s'arrête avant l'ouverture du ticket ; l'état est dans PostgreSQL et
  reprend après la décision, même si l'application a redémarré (testé).
- **Garanties** : statut initial `en_attente` imposé ; décision par `UPDATE … WHERE statut = 'en_attente'`, donc
  une seule décision possible même en cas d'appels simultanés ; rôle vérifié par le dépôt lui-même et pas seulement
  par l'interface ; journal des propositions et décisions.
- **MCP** : aucun outil d'approbation n'est exposé. Un modèle manipulé par un document piégé peut au pire proposer
  un ticket, qu'un humain verra.
- **Repli** : si le LLM échoue, l'orientation retombe sur la documentation et le ticket reprend la demande telle quelle.

# Partie IV — Sécurité et déploiement

| Risque | Mesure |
|---|---|
| Accès non autorisé | Clés de 256 bits, seule l'empreinte SHA-256 est stockée ; refus par défaut si aucune clé |
| Abus | Limite par utilisateur et par IP en cas d'échecs ; taille maximale des requêtes et fichiers |
| Fichiers piégés | Vérification du contenu, nom de fichier nettoyé, dossier temporaire |
| Injection par un document ou une photo | Contenu traité comme une donnée, outils en lecture seule, approbation humaine |
| Fuite d'information | Erreurs génériques, chemins internes retirés, secrets hors des journaux |
| Bot | Liste d'identifiants autorisés, chacun avec sa propre clé ; conversations privées uniquement |
| Conteneurs | Utilisateur non root, capacités retirées, ports ouverts sur 127.0.0.1 |

**Limites** : la limite de débit est en mémoire (un seul processus) ; pas de HTTPS intégré (à placer derrière un
reverse proxy avant toute exposition) ; l'image Docker, le vrai bot Telegram et les réponses de Qwen via Ollama restent à
valider sur une machine équipée.
