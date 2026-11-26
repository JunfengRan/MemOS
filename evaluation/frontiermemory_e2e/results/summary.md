| Condition | Pass rate (mean ± SD over repeats) | Passes | Verifier partial score | Answer time per trial (s) | Answer tokens in / cached / out (k) | Answer $ per trial | Add time per task (s, wall / model) | Add tokens in / cached / out (k) | Add $ per task |
|---|---|---|---|---|---|---|---|---|---|
| No memory | 0.0% ± 0.0 (0 / 0 / 0) | 0/18 | 0.270 | 870 | 908 / 869 / 126.6 | 0.424 | — / — | — / — / — | — |
| MemOS project memory | 0.0% ± 0.0 (0 / 0 / 0) | 0/18 | 0.397 | 828 | 1,329 / 1,281 / 121.3 | 0.544 | 786 / 770 | 1,262 / 426 / 105.4 | 0.505 |

| Task | Passes (no mem / mem) | Partial (no mem → mem) | Functional (no mem → mem) | Preference (no mem → mem) | Answer s (no mem → mem) | Answer tokens in k (no mem → mem) | Add s (wall) | Add tokens in k | Topics | Memory chars |
|---|---|---|---|---|---|---|---|---|---|---|
| awilix-release-tier-explicit | 0/3 / 0/3 | 0.00 → 0.17 | 0.00 → 0.33 | 0.00 → 0.00 | 902 → 905 | 1,049 → 1,389 | 482 | 782 | 22.7 | 9,627 |
| awilix-release-tier-implicit | 0/3 / 0/3 | 0.00 → 0.00 | 0.00 → 0.00 | 0.00 → 0.00 | 902 → 904 | 1,220 → 1,181 | 822 | 1,543 | 40.7 | 7,597 |
| cattrs-compositional-changelog | 0/3 / 0/3 | 0.09 → 0.09 | — → — | — → — | 902 → 906 | 1,119 → 2,495 | 724 | 1,003 | 15.0 | 12,782 |
| cookie-store-compositional-changelog | 0/3 / 0/3 | 0.17 → 0.33 | 0.33 → 0.67 | 0.00 → 0.00 | 902 → 906 | 665 → 1,414 | 704 | 992 | 15.7 | 10,209 |
| customer-delivery-contextual-preferences | 0/3 / 0/3 | 0.86 → 0.86 | — → — | — → — | 902 → 906 | 1,004 → 1,322 | 1,083 | 2,194 | 23.7 | 10,825 |
| dapt-intrusion-detection-workflow-learning | 0/3 / 0/3 | 0.50 → 0.93 | — → — | — → — | 712 → 442 | 394 → 170 | 903 | 1,062 | 1.0 | 2,705 |
