## Overall comparison

| Method | Diagram acc. | Diagram F1 | False-alarm rate | Finding P | Finding R | Finding F1 | Errors restored | Exact repair | Mean time (s) |
|---|---|---|---|---|---|---|---|---|---|
| M1-rules | 0.990 | 0.993 | 0.000 | 1.000 | 0.935 | 0.966 | 0.927 | 0.849 | 0.1168 |
| M2-ml | 0.927 | 0.953 | 0.228 | 0.815 | 0.925 | 0.867 | 0.590 | 0.191 | 0.0098 |

## F1 by error type

| Error type | Support | M1-rules | M2-ml |
|---|---|---|---|
| CARDINALITY_TOO_STRICT | 100 | 1.000 | 0.995 |
| CARDINALITY_REVERSED | 89 | 1.000 | 1.000 |
| PARTICIPATION_TOO_STRICT | 94 | 0.978 | 0.984 |
| INVALID_PRIMARY_KEY | 108 | 1.000 | 0.995 |
| MISSING_RELATIONSHIP | 119 | 0.828 | 0.488 |
| WRONG_REFERENCE | 90 | 1.000 | 1.000 |
