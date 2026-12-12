# mutation analysis: MUTATION_v03_r8.json

## by file

| file | mutants | killed | unobserved | survived | error | kill rate | detection rate |
|---|---|---|---|---|---|---|---|
| ll97.yaml | 122 | 109 | 0 | 13 | 0 | 89.3% | 89.3% |
| flextech.yaml | 68 | 66 | 0 | 2 | 0 | 97.1% | 97.1% |
| coned_ci.yaml | 290 | 269 | 0 | 21 | 0 | 92.8% | 92.8% |
| icap.yaml | 77 | 74 | 0 | 3 | 0 | 96.1% | 96.1% |
| stacking.yaml | 27 | 21 | 0 | 6 | 0 | 77.8% | 77.8% |
| coned_mf.yaml | 260 | 157 | 6 | 97 | 0 | 60.4% | 62.7% |
| coned_rates.yaml | 759 | 35 | 4 | 720 | 0 | 4.6% | 5.1% |
| **total** | **1603** | **731** | **10** | **862** | **0** | **45.6%** | **46.2%** |

## by class

| class | mutants | killed | unobserved | survived | error | kill rate | detection rate |
|---|---|---|---|---|---|---|---|
| param | 57 | 47 | 0 | 10 | 0 | 82.5% | 82.5% |
| drop_precondition | 141 | 127 | 5 | 9 | 0 | 90.1% | 93.6% |
| window | 96 | 57 | 0 | 39 | 0 | 59.4% | 59.4% |
| rel | 232 | 206 | 0 | 26 | 0 | 88.8% | 88.8% |
| bool | 52 | 52 | 0 | 0 | 0 | 100.0% | 100.0% |
| num | 132 | 83 | 0 | 49 | 0 | 62.9% | 62.9% |
| drop_cap | 13 | 9 | 1 | 3 | 0 | 69.2% | 76.9% |
| edge_rel | 21 | 21 | 0 | 0 | 0 | 100.0% | 100.0% |
| edge_sev | 21 | 21 | 0 | 0 | 0 | 100.0% | 100.0% |
| drop_floor | 8 | 6 | 0 | 2 | 0 | 75.0% | 75.0% |
| date | 52 | 48 | 0 | 4 | 0 | 92.3% | 92.3% |
| drop_exception | 11 | 11 | 0 | 0 | 0 | 100.0% | 100.0% |
| drop_upside | 8 | 8 | 0 | 0 | 0 | 100.0% | 100.0% |
| rate_up | 287 | 9 | 1 | 277 | 0 | 3.1% | 3.5% |
| rate_down | 287 | 8 | 2 | 277 | 0 | 2.8% | 3.5% |
| rate_zero | 162 | 18 | 1 | 143 | 0 | 11.1% | 11.7% |
| rate_swap | 23 | 0 | 0 | 23 | 0 | 0.0% | 0.0% |
| **total** | **1603** | **731** | **10** | **862** | **0** | **45.6%** | **46.2%** |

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
| coned_ci.yaml | window | 0 | 12 | 0 |
| coned_ci.yaml | num | 0 | 5 | 0 |
| coned_ci.yaml | drop_floor | 0 | 2 | 0 |
| icap.yaml | param | 0 | 1 | 0 |
| icap.yaml | drop_precondition | 0 | 2 | 0 |
| stacking.yaml | drop_precondition | 0 | 1 | 0 |
| stacking.yaml | window | 0 | 4 | 0 |
| stacking.yaml | drop_cap | 0 | 1 | 0 |
| coned_mf.yaml | param | 0 | 6 | 0 |
| coned_mf.yaml | drop_precondition | 5 | 2 | 0 |
| coned_mf.yaml | window | 0 | 18 | 0 |
| coned_mf.yaml | rel | 0 | 24 | 0 |
| coned_mf.yaml | num | 0 | 42 | 0 |
| coned_mf.yaml | drop_cap | 1 | 1 | 0 |
| coned_mf.yaml | date | 0 | 4 | 0 |
| coned_rates.yaml | rate_up | 1 | 277 | 0 |
| coned_rates.yaml | rate_down | 2 | 277 | 0 |
| coned_rates.yaml | rate_zero | 1 | 143 | 0 |
| coned_rates.yaml | rate_swap | 0 | 23 | 0 |

Identical rate mutants not run (the mutated value equals the original): 155 (rate_zero 125, rate_swap 30).
