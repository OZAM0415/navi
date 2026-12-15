# S01 synthetic cases

The small selection fixture below establishes that a useful core need not have
either derived feature. The integration runner reuses the synthetic G01
collection and verifies its actual counts and source rows. Local workbook and
vectors are synthetic test inputs or existing registered read-only assets.

| Case | Expected |
| --- | --- |
| A belongs to T1 and T2, B to T2, C unassigned and D outside the Gold window | Four document references, three links, and C and D can resolve search hits |
| Exact document key appears in another revision | A bridge or search hit referring to the other revision cannot resolve |
| Same Topic ID appears in another G01 | Reject that I01 or F01 attachment |
| Source observed zero, Publisher unknown, baseline unavailable | Preserve zero, null, and insufficient_baseline independently |
| Inactive Topic with no windows | List includes it with a null latest window |
| Industrial analysis has no matches | ready with no_match and empty matches |
| One optional artifact is absent, corrupt or stale | Core and the other independently eligible feature remain usable |
| Common authority is unreadable or rejects use | No eligible Serving view, including a previously loaded one |
