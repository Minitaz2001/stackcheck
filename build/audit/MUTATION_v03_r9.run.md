# mutation analysis: MUTATION_v03_r9.json

## by file

| file | mutants | killed | unobserved | survived | error | kill rate | detection rate |
|---|---|---|---|---|---|---|---|
| ll97.yaml | 122 | 109 | 0 | 13 | 0 | 89.3% | 89.3% |
| flextech.yaml | 68 | 66 | 0 | 2 | 0 | 97.1% | 97.1% |
| coned_ci.yaml | 290 | 275 | 0 | 15 | 0 | 94.8% | 94.8% |
| icap.yaml | 77 | 74 | 0 | 3 | 0 | 96.1% | 96.1% |
| stacking.yaml | 27 | 21 | 0 | 6 | 0 | 77.8% | 77.8% |
| coned_mf.yaml | 260 | 241 | 6 | 13 | 0 | 92.7% | 95.0% |
| coned_rates.yaml | 759 | 588 | 0 | 171 | 0 | 77.5% | 77.5% |
| **total** | **1603** | **1374** | **6** | **223** | **0** | **85.7%** | **86.1%** |

## by class

| class | mutants | killed | unobserved | survived | error | kill rate | detection rate |
|---|---|---|---|---|---|---|---|
| param | 57 | 53 | 0 | 4 | 0 | 93.0% | 93.0% |
| drop_precondition | 141 | 130 | 4 | 7 | 0 | 92.2% | 95.0% |
| window | 96 | 72 | 1 | 23 | 0 | 75.0% | 76.0% |
| rel | 232 | 230 | 0 | 2 | 0 | 99.1% | 99.1% |
| bool | 52 | 52 | 0 | 0 | 0 | 100.0% | 100.0% |
| num | 132 | 121 | 0 | 11 | 0 | 91.7% | 91.7% |
| drop_cap | 13 | 9 | 1 | 3 | 0 | 69.2% | 76.9% |
| edge_rel | 21 | 21 | 0 | 0 | 0 | 100.0% | 100.0% |
| edge_sev | 21 | 21 | 0 | 0 | 0 | 100.0% | 100.0% |
| drop_floor | 8 | 6 | 0 | 2 | 0 | 75.0% | 75.0% |
| date | 52 | 52 | 0 | 0 | 0 | 100.0% | 100.0% |
| drop_exception | 11 | 11 | 0 | 0 | 0 | 100.0% | 100.0% |
| drop_upside | 8 | 8 | 0 | 0 | 0 | 100.0% | 100.0% |
| rate_up | 287 | 204 | 0 | 83 | 0 | 71.1% | 71.1% |
| rate_down | 287 | 199 | 0 | 88 | 0 | 69.3% | 69.3% |
| rate_zero | 162 | 162 | 0 | 0 | 0 | 100.0% | 100.0% |
| rate_swap | 23 | 23 | 0 | 0 | 0 | 100.0% | 100.0% |
| **total** | **1603** | **1374** | **6** | **223** | **0** | **85.7%** | **86.1%** |

## not killed, by file and class

| file | class | unobserved | survived | error |
|---|---|---|---|---|
| ll97.yaml | drop_precondition | 0 | 3 | 0 |
| ll97.yaml | window | 0 | 5 | 0 |
| ll97.yaml | rel | 0 | 2 | 0 |
| ll97.yaml | num | 0 | 2 | 0 |
| ll97.yaml | drop_cap | 0 | 1 | 0 |
| flextech.yaml | param | 0 | 1 | 0 |
| flextech.yaml | drop_precondition | 0 | 1 | 0 |
| coned_ci.yaml | param | 0 | 2 | 0 |
| coned_ci.yaml | window | 0 | 6 | 0 |
| coned_ci.yaml | num | 0 | 5 | 0 |
| coned_ci.yaml | drop_floor | 0 | 2 | 0 |
| icap.yaml | param | 0 | 1 | 0 |
| icap.yaml | drop_precondition | 0 | 2 | 0 |
| stacking.yaml | drop_precondition | 0 | 1 | 0 |
| stacking.yaml | window | 0 | 4 | 0 |
| stacking.yaml | drop_cap | 0 | 1 | 0 |
| coned_mf.yaml | drop_precondition | 4 | 0 | 0 |
| coned_mf.yaml | window | 1 | 8 | 0 |
| coned_mf.yaml | num | 0 | 4 | 0 |
| coned_mf.yaml | drop_cap | 1 | 1 | 0 |
| coned_rates.yaml | rate_up | 0 | 83 | 0 |
| coned_rates.yaml | rate_down | 0 | 88 | 0 |

Identical rate mutants not run (the mutated value equals the original): 155 (rate_zero 125, rate_swap 30).
