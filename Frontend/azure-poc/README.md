# Azure POC Frontend Snapshot

This is the isolated frontend snapshot from the former `EcoAlCle_RADA_azure_poc` repository. It lives separately from the active main frontend under `Frontend/` so its POC-only changes do not overwrite the kiosk, Back Office, or current API proxy.

The active multi-provider AI Configuration and provider proxy are in the parent `Frontend/app/back-office/` and `Frontend/app/api/` trees. The companion POC backend is in `Backend/azure-poc/internal_api/`; run its Compose file only when intentionally testing the isolated POC.
