# Camera pilot test matrix

Use this matrix for the Azure-only Plan B pilot after Azure credentials are
configured. Record the Azure tag(s), confidence, canonical status, and whether
the backend returned a physical destination.

| Case | Trials | Captured | Azure tag / confidence | Backend status | Destination correct? | Image shows intended waste? |
| --- | ---: | ---: | --- | --- | --- | --- |
| Empty scene |  |  |  |  |  |  |
| Glass bottle |  |  |  |  |  |  |
| Plastic bottle |  |  |  |  |  |  |
| Broad/ambiguous tag |  |  |  |  |  |  |
| Condition unavailable |  |  |  |  |  |  |

For every trial, keep the request ID and verify that `azure_raw_response` is
redacted before storage. No-object frames and unsupported products inside
transparent packaging must show no bin. Visible but unclear everyday waste and
unclear recyclable cleanliness must use the backend's configured Bin 1 route.
The frontend must render only the backend destination.
