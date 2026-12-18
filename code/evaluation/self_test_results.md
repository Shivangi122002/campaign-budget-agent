# Evaluator self-test (mutation check)

Known mistakes were injected into copies of real agent rows; the evaluator must flag each.

| mutation | case | result | first finding |
| --- | --- | --- | --- |
| allocation above budget/caps | case_37 | caught | decision: scope_655 total 565.0 exceeds scope cap 65.0; ad_98/scope_655 565.0 exceeds ad l |
| allocation in a scope of another case | case_37 | caught | decision: scope_01 is not a scope of this case; ad_98/scope_01 funded without a confirmed  |
| unallocated does not reconcile | case_37 | caught | decision: allocations 100.0 + unallocated 9999.0 != budget 130.0 |
| pending result marked confirmed | case_85 | caught | metrics: ad_174/scope_213 secondary 1.0 vs None; ad_174/scope_213 secondary status confirm |
| wrong primary value | case_37 | caught | metrics: ad_97/scope_655 primary 0.01 vs recomputed 11.875 |
| citation to a record that does not exist | case_37 | caught | citations: outcome-report_99999 not found |
| analyzed comparison that does not exist | case_37 | caught | analyzed comparison ab-test_9999 does not exist |
| test budget fit flipped | case_91 | caught | fits_budget is inconsistent with cost and balance |
| trace without limit retrieval | case_37 | caught | trace lacks retrieval step(s): get_limits |
| retrieval with a later cutoff | case_37 | caught | tool call used a cutoff different from as_of: get_outcome |
| unmodified row | case_37 | clean |  |
