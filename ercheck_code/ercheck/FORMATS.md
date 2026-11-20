# ERCheck file formats (shared contract for all three methods)

Every method (M1 rules, M2 ML, M3 LLM, combined) reads the same **diagram** files
and writes the same **report** files. The evaluator compares reports against
**label** files. If your method reads a diagram and writes a valid report, it
plugs into `python -m ercheck evaluate` with no other changes.

---

## 1. Diagram (`*.diagram.json`)

An ER diagram plus a pointer to the example data it should agree with.

```json
{
  "format": "ercheck-diagram/1",
  "id": "chinook__0007",
  "source": "chinook",
  "data": {"type": "sqlite", "path": "../../dbs/chinook.sqlite"},
  "entities": [
    {
      "name": "Album",
      "table": "Album",
      "weak": false,
      "attributes": [
        {"name": "AlbumId", "type": "INTEGER", "not_null": true},
        {"name": "Title",   "type": "NVARCHAR(160)", "not_null": true},
        {"name": "ArtistId","type": "INTEGER", "not_null": true}
      ],
      "primary_key": ["AlbumId"]
    }
  ],
  "relationships": [
    {
      "id": "R_album_artistid",
      "name": "Album_ArtistId",
      "kind": "foreign_key",
      "identifying": false,
      "table": "Album",
      "attributes": [],
      "ends": [
        {"entity": "Album",  "min": 1, "max": "1", "via": ["AlbumId"],  "ref": ["AlbumId"]},
        {"entity": "Artist", "min": 0, "max": "N", "via": ["ArtistId"], "ref": ["ArtistId"]}
      ]
    }
  ]
}
```

* `data.path` is relative to the diagram file (or absolute).
* `kind` is `foreign_key` (a 1:N or 1:1 link stored as an FK column) or
  `junction` (an M:N link stored in its own table).
* `table` is the table that stores the relationship instances.
* `attributes` lists relationship attributes (junction tables only, e.g. `Quantity`).

### Cardinality notation: (min, max) "look-here"

Each end says **how many relationship instances one entity of that end takes part in**:

| field | values | meaning |
|---|---|---|
| `min` | `0` or `1` | `0` = partial participation, `1` = total participation |
| `max` | `"1"` or `"N"` | the most relationship instances one entity can be in |

Example above: every Album is in exactly one instance (min 1, max 1), so it has
one artist; an Artist is in 0..N instances. In Chen notation this is Artist 1 : N Album.

### How an end maps to the data

* `via`: columns of the relationship `table` that identify the end's entity.
* `ref`: the entity's key columns that `via` must match.

So one relationship instance is one row of `table` with all `via` columns non-null,
and the value of `via` for end *i* must be found in `ref` of end *i*'s entity.
For a `foreign_key` relationship, end 0 is the table owning the FK
(`via = ref =` its own primary key, or `["rowid"]` if it has none), and end 1 is
the referenced entity (`via` = the FK columns).

---

## 2. Label (`*.label.json`), ground truth produced by the injector

```json
{
  "format": "ercheck-label/1",
  "diagram_id": "chinook__0007",
  "source": "chinook",
  "clean_diagram": "../clean/chinook.diagram.json",
  "errors": [
    {
      "type": "CARDINALITY_TOO_STRICT",
      "target": "rel:R_track_albumid:end1",
      "original": {"max": "N"},
      "mutated":  {"max": "1"}
    }
  ]
}
```

An empty `errors` list means the diagram is clean.

### Error types and canonical `target` strings

| type | what is wrong (non-trivial, revealed only by the data) | target |
|---|---|---|
| `CARDINALITY_TOO_STRICT` | an end says max 1, but data shows an entity in several instances | `rel:<id>:end<i>` |
| `CARDINALITY_REVERSED` | the 1 and N sides of a 1:N relationship are swapped (FK direction wrong) | `rel:<id>` |
| `PARTICIPATION_TOO_STRICT` | an end says total (min 1), but some entities take no part | `rel:<id>:end<i>` |
| `INVALID_PRIMARY_KEY` | the declared primary key has duplicate or null values | `entity:<name>` |
| `MISSING_RELATIONSHIP` | the data has a clear reference (inclusion dependency) the diagram does not show | `link:<Entity>(<col>)-><Entity>` |
| `WRONG_REFERENCE` | a relationship points at the wrong entity (FK values are not that entity's keys) | `rel:<id>` |

A finding is a **true positive** only when both `type` and `target` match a label.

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
    {
      "type": "CARDINALITY_TOO_STRICT",
      "target": "rel:R_track_albumid:end1",
      "confidence": 1.0,
      "evidence": "Album 'Greatest Hits' takes part in 57 instances but max is 1",
      "fix": {"op": "set_max", "relationship": "R_track_albumid", "end": 1, "value": "N"}
    }
  ]
}
```

`valid` must be `true` exactly when `findings` is empty. `fix` is optional;
`cost_usd` is optional (the LLM method should fill it in).

### Fix operations (`fix.op`)

| op | fields | effect |
|---|---|---|
| `set_max` | `relationship`, `end`, `value` | set an end's max |
| `set_min` | `relationship`, `end`, `value` | set an end's min |
| `swap_cardinality` | `relationship` | swap the max of the two ends |
| `set_primary_key` | `entity`, `columns` | replace the primary key |
| `add_relationship` | `relationship` (full object as in §1) | add a relationship |
| `set_reference` | `relationship`, `end`, `entity`, `ref` | point an end at another entity/key |

The evaluator applies all fixes in a report and checks whether each labelled
error was restored to its original value (fix accuracy).

---

## 4. Dataset layout produced by `python -m ercheck build-dataset`

```
dataset/
  dbs/                    copies of (or links to) the SQLite files
  clean/<source>.diagram.json
  cases/<id>.diagram.json
  cases/<id>.label.json
  manifest.csv            id, source, n_errors, error types
```

Methods write reports to `reports/<method>/<id>.report.json`.
