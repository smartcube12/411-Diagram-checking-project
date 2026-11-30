## Overall comparison

| Method | Diagram acc. | Diagram F1 | False-alarm rate | Finding P | Finding R | Finding F1 | Errors restored | Exact repair | Mean time (s) |
|---|---|---|---|---|---|---|---|---|---|
| M1-rules | 0.990 | 0.993 | 0.000 | 1.000 | 0.934 | 0.966 | 0.926 | 0.849 | 0.1348 |
| M2-ml | 0.925 | 0.951 | 0.225 | 0.799 | 0.911 | 0.852 | 0.896 | 0.480 | 0.0151 |

## F1 by error type

| Error type | Support | M1-rules | M2-ml |
|---|---|---|---|
| CARDINALITY_TOO_STRICT | 100 | 1.000 | 0.985 |
| CARDINALITY_REVERSED | 90 | 1.000 | 1.000 |
| PARTICIPATION_TOO_STRICT | 92 | 0.978 | 0.947 |
| INVALID_PRIMARY_KEY | 106 | 1.000 | 0.995 |
| MISSING_RELATIONSHIP | 119 | 0.828 | 0.455 |
| WRONG_REFERENCE | 88 | 1.000 | 1.000 |
