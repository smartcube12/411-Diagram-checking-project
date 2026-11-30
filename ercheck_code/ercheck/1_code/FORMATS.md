# ERCheck file formats

| File | Format | Who writes it |
|---|---|---|
| ER diagram (input) | **PlantUML Chen ER diagram**, `*.puml` (standard, drawable) | converter, injector, or a person |
| Example data (input) | SQLite database | given |
| Label (ground truth) | JSON, `*.label.json` | injector |
| Report (output) | JSON, `*.report.json` | every method |

Every method (M1 rules, M2 ML, M3 LLM, combined) reads the same diagrams and
writes the same reports; `python -m ercheck evaluate` compares reports with labels.

---

## 1. Diagram: PlantUML Chen notation (`*.puml`)

We use PlantUML's published ER syntax (<https://plantuml.com/er-diagram>,
`@startchen`). Any PlantUML viewer draws these files as classic Chen ER
diagrams: rectangles (entities, double = weak), diamonds (relationships,
double = identifying), ovals (attributes, underlined = key), and (min,max)
labels on the lines. We did not invent a format.

```plantuml
@startchen
' ercheck: data=../dbs/chinook.sqlite
entity Album {
  AlbumId <<key>>
  Title
}
entity Artist {
  ArtistId <<key>>
  Name
}
relationship Album_ArtistId {
}
Album_ArtistId =(1,1)= Album
Album_ArtistId -(0,N)- Artist
@endchen
```

| Element | Syntax |
|---|---|
| entity / weak entity | `entity Album {` … `}` / `entity bed <<weak>> {` |
| key attribute | `AlbumId <<key>>` |
| composite key | `bed_key <<key>> {` `ward_id` `bed_no` `}` |
| relationship / identifying | `relationship Plays {` … `}` / `relationship Has <<identifying>> {` |
| relationship attribute | an attribute inside the relationship block (e.g. `Quantity`) |
| name with spaces | `relationship "Order Details" as Order_Details {` |
| participation line | `-` partial, `=` total |
| cardinality | `(min,max)`, e.g. `-(0,N)-`; classic ratio labels `-1-`, `-N-` also accepted |

### Cardinality: (min,max), "look-here"

The label on the line from relationship R to entity E says **in how many
instances of R one E takes part** (Elmasri & Navathe's (min,max) notation):

| | values | meaning |
|---|---|---|
| min | 0 or 1 | 0 = partial participation (`-`), 1 = total (`=`) |
| max | 1 or N | the most instances one entity can be in |

`Album_ArtistId =(1,1)= Album` reads: every album is in exactly one instance (has one artist).
`Album_ArtistId -(0,N)- Artist` reads: an artist is in zero or more instances.
In ratio terms that is Artist 1 : N Album. Ratio labels (`-1-`, `-N-`) are
"look-across" in Chen's original notation and are converted automatically.

The **end order** of a relationship is the order of its lines in the file:
`end0` is the first line, `end1` the second. For a foreign-key relationship the
first line goes to the entity whose table holds the foreign key.

### How a diagram is linked to the data (ER-to-relational mapping)

Nothing beyond the drawing is needed:

1. An entity maps to the table with the same name.
2. A relationship whose name is a table that is not an entity is an **M:N
   relationship** stored in that junction table (e.g. `PlaylistTrack`).
3. Any other binary relationship is stored as a **foreign key**. To find the
   column: if the name is `<Table>_<column>` (e.g. `Album_ArtistId`), that
   column; otherwise the foreign key the database declares between the two
   tables; otherwise a column named like the other entity's key.
   Free-text names such as `MAJORS_IN` work as long as the two tables are linked once.

The comment line `' ercheck: data=<path>` (a PlantUML comment, ignored when
drawing) says where the example data is, relative to the diagram file. For a
diagram without it, pass `--db path/to.sqlite`.

---

## 2. Label (`*.label.json`), ground truth from the injector

```json
{
  "format": "ercheck-label/1",
  "diagram_id": "chinook__0007",
  "source": "chinook",
  "clean_diagram": "../clean/chinook.puml",
  "errors": [
    {"type": "CARDINALITY_TOO_STRICT", "target": "rel:Track_AlbumId:end1",
     "original": {"max": "N"}, "mutated": {"max": "1"}}
  ]
}
```

An empty `errors` list means the diagram is correct.

### Error types and `target` strings

| type | what is wrong (non-trivial: only the data reveals it) | target |
|---|---|---|
| `CARDINALITY_TOO_STRICT` | an end says max 1, but an entity takes part several times | `rel:<relationship>:end<i>` |
| `CARDINALITY_REVERSED` | the 1 and N sides of a 1:N relationship are swapped | `rel:<relationship>` |
| `PARTICIPATION_TOO_STRICT` | an end says total (min 1), but some entities take no part | `rel:<relationship>:end<i>` |
| `INVALID_PRIMARY_KEY` | the declared key has duplicate or null values | `entity:<entity>` |
| `MISSING_RELATIONSHIP` | a column clearly references another entity, but no relationship is drawn (it is drawn as a plain attribute) | `link:<Entity>(<column>)-><Entity>` |
| `WRONG_REFERENCE` | a relationship connects to the wrong entity | `rel:<relationship>` |

A finding is correct only when both `type` and `target` match a label.

---

## 3. Report (`*.report.json`), written by every method

```json
{
  "format": "ercheck-report/1",
  "diagram_id": "chinook__0007",
  "method": "M1-rules",
  "valid": false,
  "runtime_sec": 0.042,
  "cost_usd": 0.0,
  "findings": [
    {"type": "CARDINALITY_TOO_STRICT", "target": "rel:Track_AlbumId:end1", "confidence": 1.0,
     "evidence": "265 Album entities take part more than once (e.g. 141 in 57 instances) but max is 1",
     "fix": {"op": "set_max", "relationship": "Track_AlbumId", "end": 1, "value": "N"}}
  ]
}
```

`valid` is `true` exactly when `findings` is empty. `fix` and `cost_usd` are optional.

| fix `op` | fields | effect |
|---|---|---|
| `set_max` / `set_min` | `relationship`, `end`, `value` | change an end's max / min |
| `swap_cardinality` | `relationship` | swap the max of the two ends |
| `set_primary_key` | `entity`, `columns` | replace the primary key |
| `add_relationship` | `relationship` (in-memory form, see `ercheck/model.py`) | draw a missing relationship |
| `set_reference` | `relationship`, `end`, `entity`, `ref` | connect an end to another entity |

`render --repaired` applies the fixes and draws the repaired diagram.

---

## 4. Dataset layout (`python -m ercheck build-dataset`)

```
dataset/
  dbs/                      the SQLite databases
  clean/<source>.puml       correct diagram of each database
  cases/<id>.puml           test diagram (correct or with injected errors)
  cases/<id>.label.json     its answer key, never read by a method
  manifest.csv              id, source, number and types of errors
  dataset_stats.md          Table 1 of the paper
reports/<method>/<id>.report.json
```
