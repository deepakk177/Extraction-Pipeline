# Food Formulation ETL Pipeline Explanation

This document explains the architecture, logic, and data flow of our ETL pipeline, which converts heterogeneous raw datasets (structured, semi-structured, and unstructured) into clean, de-duplicated, and referentially sound CSV files ready for import into a Neo4j Graph Database.

---

## 1. High-Level Data Transformation Flow

The pipeline converts raw data into a graph database through a three-stage process:

```mermaid
flowchart LR
    subgraph Raw Data [1. Raw Data Lake]
        direction TB
        JSON[JSON: USDA, OFF, FooDB, Codex]
        TSV[TSV: FSBI-DB]
        XML[XML: FDA eCFR]
        PDF[PDF: FSSAI]
        TXT[TXT: Guidelines]
    end

    subgraph Module1 [2. Module 1: Entity Builder]
        MB[entity_builder.py]
        Norm[Name Normalization & Fuzzy Matching]
        UUID[Deterministic Category-Scoped UUIDs]
    end

    subgraph Module2 [3. Module 2: Relationship Builder]
        RB[relationship_builder.py]
        Edge[Edge Assembly via ID Resolution]
    end

    subgraph Module3 [4. Module 3: Validator & Export]
        VAL[validator.py]
        Header[Neo4j Schema Formatting]
    end

    Raw Data --> Module1
    Module1 -->|11 Master Nodes| P[processed/ folder]
    P --> Module2
    Module2 -->|13 Relationship Edges| P
    P --> Module3
    Module3 -->|Neo4j-Ready Nodes & Edges| G[graph/ folder]
    Module3 -->|Audit Report| VR[validation_report.json]
```

---

## 2. Step-by-Step Pipeline Mechanics & Examples

### Step 1: Ingestion & Utility Layer (`src/utils/`)

#### Purpose
Normalizes noisy strings, formats timestamps, parses documents, and generates reproducible IDs.

#### Why It Is Important
Raw datasets are heterogeneous. For example, text guidelines contain unstructured paragraphs, whereas USDA databases are deeply nested JSON files. We need unified parsers and deterministic keys to ensure that data can be cleanly matched and integrated downstream.

```mermaid
graph TD
    Raw[Raw File Path] --> Choose{File Extension?}
    Choose -->|XML| XMLParser[BS4 XML Parser]
    Choose -->|PDF| PDFParser[PyMuPDF Text Extractor]
    Choose -->|TXT| RegexParser[Regex Guideline Parser]
    XMLParser --> Dict[Standard Python Dictionary]
    PDFParser --> Dict
    RegexParser --> Dict
```

#### Code Files
1.  **[parsers.py](file:///c:/Users/asus/.gemini/antigravity/scratch/extraction_scrapper_pipeline/src/utils/parsers.py)**: Contains BeautifulSoup XML parsing for FDA CFR regulations, fitz (PyMuPDF) text extraction for FSSAI PDFs, and regex extractions for TXT process guidelines.
2.  **[helpers.py](file:///c:/Users/asus/.gemini/antigravity/scratch/extraction_scrapper_pipeline/src/utils/helpers.py)**: Handles name normalization (`normalize_name`), deterministic `uuid5` generation (`generate_uuid`), and fuzzy Levenshtein similarity matching (`get_similarity`).

#### Example: Regex Guideline Parser
*   **Sample Input (Raw Guideline Text)**:
    ```
    GUIDELINE DOCUMENT ID: GD-001
    OPERATION: Twin-screw cold extrusion of protein bar formulations.
    EQUIPMENT: Werner & Pfleiderer ZSK 25 twin-screw extruder.
    PARAMETERS:
      - Screw Speed: 150 RPM
      - Feed Rate: 10 kg/hr
      - Pressure: 15 bar
    ```
*   **Sample Output (Parsed dictionary)**:
    ```python
    {
        "guideline_id": "GD-001",
        "operation": "Twin-screw cold extrusion of protein bar formulations.",
        "equipment": "Werner & Pfleiderer ZSK 25 twin-screw extruder.",
        "parameters": {
            "speed_rpm": 150,
            "feed_rate_kghr": 10,
            "pressure_bar": 15
        }
    }
    ```

---

### Step 2: Module 1 - Canonical Entity Builder (`src/entity_builder.py`)

#### Purpose
Extracts individual concepts (Ingredients, Products, Processes, Regulations, etc.) and compiles them into **11 Master Node Tables**.

#### Why It Is Important
1.  **Fuzzy De-duplication**: Prevents identical ingredients from being registered multiple times.
2.  **Collision Prevention**: Ensures that homonyms (such as `"Vanilla"` the ingredient and `"vanilla"` the flavor descriptor) get unique category-scoped IDs.
3.  **Provenance**: Links each node to an entry in `evidence.csv` so we can trace its exact origin.

```mermaid
flowchart TD
    Input[Ingredient Name: 'whey protein isolate'] --> Norm[Normalize: 'whey protein isolate']
    Norm --> RegistryCheck{Exist in Ingredients Registry?}
    RegistryCheck -->|Exact Match| GetID[Retrieve Existing ID]
    RegistryCheck -->|No Exact Match| FuzzyCheck{Fuzzy Match >= 90%?}
    FuzzyCheck -->|Yes: matches 'Whey Protein Isolate'| UpdateRegistry[Map to Existing ID]
    FuzzyCheck -->|No| GenID[Generate deterministic UUID based on 'ingredients:whey protein isolate']
    GenID --> AddRegistry[Add to Registry and Append to CSV]
```

#### How It Works
*   **Fuzzy Matching**: Standardizes casing and reduces multiple whitespaces. When it finds a new name, it checks the category registry using Levenshtein distance. If it matches an existing entry (score >= 90%), it returns the existing ID instead of writing a duplicate.
*   **UUID Scoping**: Prepend the registry prefix to the normalized name:
    $$\text{Node UUID} = \text{uuid5}(\text{Namespace}, \text{registry\_name} + \text{":"} + \text{normalized\_name})$$

#### Example: Merging Synonyms & Preventing Collisions
*   **Sample Input**:
    -   *Entity A*: `"Whey Protein Isolate"` (USDA dataset)
    -   *Entity B*: `"whey protein isolate"` (recipe dataset)
    -   *Entity C*: `"cinnamon"` (as an ingredient) vs. *Entity D*: `"cinnamon"` (as an odor sensory descriptor)
*   **Sample Output**:
    -   *Entity A* and *Entity B* resolve to a single node in `ingredients.csv`:
        -   ID: `b8719de2-9856-5fa4-ab56-11f87968a3ef`
        -   Canonical Name: `"Whey Protein Isolate"`
    -   *Entity C* resolves to `ingredients.csv` with ID `7e1a3bc8-...` (based on key `ingredients:cinnamon`).
    -   *Entity D* resolves to `sensory_properties.csv` with ID `2fd5a89c-...` (based on key `sensory_properties:cinnamon`).

---

### Step 3: Module 2 - Relationship Builder (`src/relationship_builder.py`)

#### Purpose
Builds semantic edges (links) between the resolved nodes.

#### Why It Is Important
A graph database relies on edges to enable path queries. This module connects nodes (e.g. linking an Ingredient to the Product it belongs to, or to the Regulatory limit governing it) to form the actual graph topology.

```mermaid
flowchart LR
    EdgeSource[Source Entity Name] --> MapLookup1[Node UUID Registry]
    EdgeTarget[Target Entity Name] --> MapLookup2[Node UUID Registry]
    MapLookup1 -->|Resolve ID| LinkBuilder[Link Edge Builder]
    MapLookup2 -->|Resolve ID| LinkBuilder
    LinkBuilder -->|Write row| RelationshipCSV[Relationship Edge CSV]
```

#### How It Works
1.  Loads the master node CSVs to register `normalized_name -> resolved_uuid` maps.
2.  Parses the raw association datasets (recipes, database rows, guidelines).
3.  Looks up the UUIDs for both the source name and target name and outputs a link entry.

#### Example: Recipe Ingredient-Product Link
*   **Sample Input**:
    -   Recipe Title: `"Chocolate Brownie"` (Product ID: `b95e1c01-7fa1-5a23-bc2a-e1cf8976bcf1`)
    -   Ingredient: `"Cocoa Powder"` (Ingredient ID: `f2a7db68-e56c-59bc-a10c-1123fa789fcf`)
*   **Sample Output** (edge row appended to `ingredient_product.csv`):
    ```csv
    source_node_id,target_node_id,relationship_type,confidence,evidence_id,source_dataset
    f2a7db68-e56c-59bc-a10c-1123fa789fcf,b95e1c01-7fa1-5a23-bc2a-e1cf8976bcf1,CONSTITUENT_OF,1.0,evidence:Recipe1M+_recipe1m_sample.json_Recipe1M formula Chocolate Brownie_,Recipe1M+
    ```

---

### Step 4: Module 3 - Validation and Graph Export (`src/validator.py`)

#### Purpose
Audits the entire processed dataset for integrity and formats headers for Neo4j Bulk Import.

#### Why It Is Important
If database imports contain orphan edges (links pointing to missing IDs) or duplicate primary keys, the graph load will fail or corrupt. The validator guarantees referential and structural consistency.

```mermaid
flowchart TD
    Rels[Relationship CSV: source_node_id, target_node_id] --> CheckOrphan{Are IDs in master node sets?}
    CheckOrphan -->|No| Fail[Log error & fail validation]
    CheckOrphan -->|Yes| FormatHeaders[Map headers: id -> id:ID, add :LABEL & :TYPE]
    FormatHeaders --> Export[Save to graph/ folder]
```

#### How It Works
1.  Checks all Node CSVs to ensure `id` fields are unique and non-null.
2.  Scans Relationship CSVs to ensure every `source_node_id` and `target_node_id` exists in the master node sets.
3.  Renames column headers to Neo4j database import syntax (e.g. adding `:LABEL`, `:TYPE`, `:START_ID`, `:END_ID`).
4.  Generates a validation audit report summarizing the graph metrics.

#### Example: Neo4j Schema Export
*   **Sample Input (Tabular intermediate CSV)**:
    -   File: `ingredients.csv`
    -   Headers: `id`, `canonical_name`, `description`
*   **Sample Output (Neo4j-Ready exported CSV)**:
    -   File: `graph/ingredients.csv`
    -   Headers: `id:ID`, `canonical_name`, `description`, `:LABEL` (value of label is `"Ingredient"`)

---

## 3. Running the Pipeline
To execute the pipeline, run the following commands sequentially from the project root:

```powershell
# 1. Extract Master Entities
python src/entity_builder.py

# 2. Extract Relationships
python src/relationship_builder.py

# 3. Validate & Export Neo4j Graph CSVs
python src/validator.py
```
